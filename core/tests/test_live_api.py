"""Testes isolados: respostas sintéticas são apenas fixtures unitárias."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from cryptography.fernet import InvalidToken

from core.live_api.catalog import Catalog, SourceInput, SourceUpdate, api_key_value, public_source, operations, parse_spec, public_https_url, suggested_datasets, fetch_spec
from core.live_api.service import LiveService, bind_sql_parameters, extract, execution_error, plan
from core.errors.exceptions import DataExtractionError
from core.adapters.api_adapter import APISourceAdapter
from core.auth.client_credentials_client import ClientCredentialsClient
from core.auth.oauth2_client import OAuth2Client
from core.live_api.http import get as pinned_https_get
from core.live_api.snapshots import Snapshot, prune_source_snapshots, source_folder
from threading import Event


def api_response(schema):
    return {"200": {"content": {"application/json": {"schema": schema}}}}


SPEC = {
    "openapi": "3.0.3", "info": {"title": "Fixture", "version": "1"},
    "components": {"schemas": {"Item": {"type": "object", "properties": {"id": {"type": "integer"}, "group": {"type": "string"}}}}},
    "paths": {
        "/items": {"get": {"operationId": "listItems", "parameters": [{"name": "group", "in": "query", "required": False, "schema": {"type": "string"}}], "responses": api_response({"type": "object", "properties": {"items": {"type": "array", "items": {"$ref": "#/components/schemas/Item"}}}})}},
        "/groups": {"get": {"operationId": "listGroups", "responses": api_response({"type": "array", "items": {"type": "object", "properties": {"group": {"type": "string"}}}})}},
        "/items/{id}": {"get": {"operationId": "getItem", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}], "responses": api_response({"$ref": "#/components/schemas/Item"})}},
    },
}


def response(payload):
    r = requests.Response()
    r.status_code = 200
    import json
    r._content = json.dumps(payload).encode()
    return r


class LiveApiTests(unittest.TestCase):
    def test_saved_key_decryption_failure_explains_recovery(self):
        message = execution_error(InvalidToken())
        self.assertIn("Edite a conexão", message)
        self.assertIn("API Key", message)

    def test_upstream_http_errors_are_actionable_without_response_body(self):
        cases = {404: "URL base", 429: "limitou", 500: "HTTP 500"}
        for status, expected in cases.items():
            with self.subTest(status=status):
                upstream = requests.Response()
                upstream.status_code = status
                upstream._content = b"sensitive-upstream-body"
                try:
                    raise DataExtractionError("retry exhausted") from requests.HTTPError(response=upstream)
                except DataExtractionError as exc:
                    message = execution_error(exc)
                self.assertIn(expected, message)
                self.assertNotIn("sensitive-upstream-body", message)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.catalog = Catalog(Path(self.temp.name))
        self.input = SourceInput(name="Fixture", base_url="https://example.com", spec=SPEC, datasets=[
            {"name": "items", "operation_id": "listItems", "data_path": "items", "pagination": {"mode": "page", "size": 2, "page_param": "page", "size_param": "limit"}},
            {"name": "groups", "operation_id": "listGroups", "pagination": {"mode": "none"}},
            {"name": "item_detail", "operation_id": "getItem", "pagination": {"mode": "none"}},
        ])
        with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
            self.source = self.catalog.create("alice", self.input)

    def tearDown(self):
        self.temp.cleanup()

    def test_openapi_ref_and_operations(self):
        parsed = parse_spec(__import__("json").dumps(SPEC))
        ops = operations(parsed)
        self.assertEqual(len(ops), 3)
        self.assertEqual(next(o for o in ops if o["operation_id"] == "getItem")["response_schema"]["properties"]["id"]["type"], "integer")
        self.assertEqual(next(o for o in ops if o["operation_id"] == "getItem")["parameters"][0]["in"], "path")

    def test_recursive_spec_reference_is_rejected_before_expansion(self):
        import json
        recursive = {"openapi": "3.0.3", "info": {"title": "Recursive", "version": "1"},
                     "paths": {}, "components": {"schemas": {"Node": {"$ref": "#/components/schemas/Node"}}}}
        with self.assertRaisesRegex(ValueError, "recursiva"):
            parse_spec(json.dumps(recursive))

    def test_catalog_isolation_and_secret_validation(self):
        self.assertIsNone(self.catalog.get("bob", self.source["id"]))
        bad = self.input.model_copy(update={"auth": {"kind": "api_key", "key_env": "KEY", "token": "secret"}})
        with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
            with self.assertRaises(ValueError):
                self.catalog.create("alice", bad)

    def test_api_key_encrypted_and_edit_persists_mapping(self):
        with patch.dict("os.environ", {"LIVE_API_INTERNAL_KEY": "test-secret-long-enough-for-live-api-credentials"}):
            with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
                created = self.catalog.create("alice", self.input.model_copy(update={"auth": {
                    "kind": "api_key", "key_value": "private-test-key", "header_name": "X-Test"
                }}))
                datasets = [dict(item) for item in created["datasets"]]
                datasets[0]["name"] = "renamed_items"
                updated = self.catalog.update("alice", created["id"], SourceUpdate(
                    name="Edited API", tenant_id="default", base_url="https://example.com",
                    auth={"kind": "api_key", "header_name": "X-New"}, datasets=datasets,
                ))
            saved = (self.catalog._folder("alice") / f"{created['id']}.json").read_text()
            self.assertNotIn("private-test-key", saved)
            self.assertEqual(api_key_value(updated["auth"]), "private-test-key")
            self.assertEqual(public_source(updated)["auth"], {"kind": "api_key", "header_name": "X-New", "has_key": True})
            self.assertNotIn("key_ciphertext", str(public_source(updated)))
            self.assertEqual(self.catalog.get("alice", created["id"])["datasets"][0]["name"], "renamed_items")
            self.assertEqual(next(item for item in self.catalog.list("alice") if item["id"] == created["id"])["name"], "Edited API")

    def test_saved_api_key_reaches_sql_request_header_without_leaking(self):
        secret = "test-secret-long-enough-for-live-api-credentials"
        key = "integration-fixture-key"
        with patch.dict("os.environ", {"LIVE_API_INTERNAL_KEY": secret}):
            with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
                source = self.catalog.create("alice", self.input.model_copy(update={"auth": {
                    "kind": "api_key", "key_value": key, "header_name": "Authorization", "key_prefix": "Bearer "
                }}))
            self.assertNotIn(key, str(public_source(source)))
            self.assertNotIn(key, (self.catalog._folder("alice") / f"{source['id']}.json").read_text())
            calls = []
            def fake_http_get(url, **kwargs):
                calls.append((url, kwargs["headers"], kwargs["params"]))
                return response([{"group": "Dogs"}])
            service = LiveService(self.catalog)
            with patch("core.live_api.service._safe_http_get", side_effect=fake_http_get):
                eid = service.start("alice", source["id"], 'SELECT * FROM groups WHERE "group" = \'Dogs\'')
                for _ in range(100):
                    result = service.get("alice", eid)
                    if result["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.05)
            self.assertEqual(result["status"], "completed", result["error"])
            self.assertEqual(result["result"]["rows"], [{"group": "Dogs"}])
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1]["Authorization"], f"Bearer {key}")
            self.assertNotIn(key, str(result))

    def test_environment_api_key_reaches_sql_request_header(self):
        key = "environment-fixture-key"
        with patch.dict("os.environ", {"LIVE_TEST_API_KEY": key, "LIVE_API_ALLOWED_SECRET_ENVS": "LIVE_TEST_API_KEY"}):
            with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
                source = self.catalog.create("alice", self.input.model_copy(update={"auth": {
                    "kind": "api_key", "key_env": "LIVE_TEST_API_KEY", "header_name": "X-Test-Key"
                }}))
            calls = []
            def fake_http_get(url, **kwargs):
                calls.append(kwargs["headers"])
                return response([{"group": "Dogs"}])
            service = LiveService(self.catalog)
            with patch("core.live_api.service._safe_http_get", side_effect=fake_http_get):
                eid = service.start("alice", source["id"], "SELECT * FROM groups")
                for _ in range(100):
                    result = service.get("alice", eid)
                    if result["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.05)
            self.assertEqual(result["status"], "completed", result["error"])
            self.assertEqual(calls[0]["X-Test-Key"], key)

    def test_rejected_api_key_has_actionable_error_without_exposing_key(self):
        key = "rejected-fixture-key"
        with patch.dict("os.environ", {"LIVE_API_INTERNAL_KEY": "test-secret-long-enough-for-live-api-credentials", "API_BACKOFF_BASE": "0"}):
            with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
                source = self.catalog.create("alice", self.input.model_copy(update={"auth": {
                    "kind": "api_key", "key_value": key, "header_name": "X-Test-Key"
                }}))
            denied = response({"error": "denied"})
            denied.status_code = 401
            service = LiveService(self.catalog)
            with patch("core.live_api.service._safe_http_get", return_value=denied):
                eid = service.start("alice", source["id"], "SELECT * FROM groups")
                for _ in range(100):
                    result = service.get("alice", eid)
                    if result["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.05)
            self.assertEqual(result["status"], "failed")
            self.assertIn("HTTP 401", result["error"])
            self.assertIn("header", result["error"])
            self.assertNotIn(key, result["error"])

    def test_sync_preserves_mapping_and_rejects_removed_operation(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/new"] = {"get": {"operationId": "newOperation", "responses": api_response({"type": "array", "items": {"type": "object"}})}}
        with patch("core.live_api.catalog.public_https_url", return_value="https://example.com/openapi.json"):
            source, diff = self.catalog.sync("alice", self.source["id"], updated, "https://example.com/openapi.json")
        self.assertEqual(diff["added"], ["newOperation"])
        self.assertEqual(self.catalog.get("alice", self.source["id"])["spec_url"], "https://example.com/openapi.json")
        self.assertEqual(source["datasets"][:len(self.source["datasets"])], self.source["datasets"])
        self.assertIn("new", [item["name"] for item in source["datasets"]])
        del updated["paths"]["/items"]
        with self.assertRaises(ValueError):
            self.catalog.sync("alice", self.source["id"], updated)

    def test_add_dataset_to_existing_source(self):
        new_op = __import__("copy").deepcopy(SPEC)
        new_op["paths"]["/inventory"] = {"get": {"operationId": "getInventory", "parameters": [{"name": "cursor", "in": "query", "schema": {"type": "string"}}], "responses": api_response({"type": "object"})}}
        source, _ = self.catalog.sync("alice", self.source["id"], new_op)
        from core.live_api.catalog import Dataset
        mapped = self.catalog.add_dataset("alice", source["id"], Dataset(name="store_inventory", operation_id="getInventory", pagination={"mode": "none"}))
        self.assertIn("store_inventory", [d["name"] for d in mapped["datasets"]])
        with self.assertRaises(ValueError):
            self.catalog.add_dataset("alice", source["id"], Dataset(name="another", operation_id="getInventory", pagination={"mode": "none"}))

    def test_auto_map_gets_without_overwriting_existing_mapping(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/store/inventory"] = {"get": {"operationId": "getInventory", "responses": api_response({"type": "object", "additionalProperties": {"type": "integer"}})}}
        updated["paths"]["/auth/logout"] = {"get": {"operationId": "logout", "responses": {"204": {}}}}
        updated["paths"]["/cursor-items"] = {"get": {"operationId": "cursorItems", "parameters": [{"name": "cursor", "in": "query", "schema": {"type": "string"}}], "responses": api_response({"type": "array", "items": {"type": "object"}})}}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        # Simulate a source imported by an older version before auto mapping.
        source["datasets"] = [item for item in source["datasets"] if item["operation_id"] != "getInventory"]
        path = self.catalog._folder("alice") / f"{source['id']}.json"
        path.write_text(__import__("json").dumps(source), encoding="utf-8")
        suggestions, skipped = suggested_datasets(source["operations"], source["datasets"])
        self.assertEqual([item.name for item in suggestions], ["store_inventory"])
        self.assertEqual({item["operation_id"] for item in skipped}, {"logout", "cursorItems"})
        mapped = self.catalog.list("alice")[0]
        self.assertIn("store_inventory", [item["name"] for item in mapped["datasets"]])
        self.assertEqual(mapped["datasets"][:len(self.source["datasets"])], self.source["datasets"])
        _, again = self.catalog.auto_map("alice", source["id"])
        self.assertEqual(again["added"], [])

    def test_auto_map_paginated_records_with_nested_allof(self):
        spec = __import__("copy").deepcopy(SPEC)
        spec["paths"]["/invoices"] = {"get": {
            "operationId": "listInvoices",
            "parameters": [
                {"name": "pagina", "in": "query", "schema": {"type": "integer"}},
                {"name": "limite", "in": "query", "schema": {"type": "integer"}},
            ],
            "responses": api_response({"type": "object", "properties": {
                "data": {"type": "array", "items": {"allOf": [{"allOf": [
                    {"type": "object", "properties": {"id": {"type": "integer"}}},
                ]}]}}
            }}),
        }}
        dataset = next(item for item in suggested_datasets(operations(spec))[0]
                       if item.operation_id == "listInvoices")
        self.assertEqual(dataset.name, "invoices")
        self.assertEqual(dataset.data_path, "data")
        self.assertEqual(dataset.pagination.mode, "page")
        self.assertEqual((dataset.pagination.page_param, dataset.pagination.size_param),
                         ("pagina", "limite"))

    def test_source_list_upgrades_parameter_metadata_from_saved_spec(self):
        path = self.catalog._folder("alice") / f"{self.source['id']}.json"
        stale = self.catalog.get("alice", self.source["id"])
        stale["operations"][0]["parameters"][0] = {"name": "group", "in": "query", "required": False, "type": "string"}
        path.write_text(__import__("json").dumps(stale), encoding="utf-8")
        source = self.catalog.list("alice")[0]
        parameter = next(op for op in source["operations"] if op["operation_id"] == "listItems")["parameters"][0]
        self.assertIn("enum", parameter)
        self.assertIn("default", parameter)
        self.assertEqual(self.catalog.get("alice", self.source["id"])["operations"], source["operations"])

    def test_mapped_inventory_object_executes_as_one_row(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/store/inventory"] = {"get": {"operationId": "getInventory", "responses": api_response({"type": "object", "additionalProperties": {"type": "integer"}})}}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        self.assertIn("store_inventory", [item["name"] for item in source["datasets"]])
        service = LiveService(self.catalog)
        def fake_request(adapter, url, params, limiter):
            self.assertTrue(url.endswith("/store/inventory"))
            return response({"available": 7, "pending": 2, "placed": 3})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"], "SELECT available, pending FROM store_inventory")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [{"available": 7, "pending": 2}])
        self.assertIn("placed", [column["name"] for column in result["result"]["dataset_columns"]["store_inventory"]])

    def test_array_query_parameter_uses_virtual_sql_column(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/pet/findByTags"] = {"get": {
            "operationId": "findByTags",
            "parameters": [{"name": "tags", "in": "query", "required": True,
                            "description": "Tags to filter by", "schema": {"type": "array", "items": {"type": "string"}}}],
            "responses": api_response({"type": "array", "items": {"type": "object", "properties": {"tags": {"type": "array"}}}}),
        }}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        self.assertIn("pet_find_by_tags", [item["name"] for item in source["datasets"]])
        param = next(op for op in public_source(source)["operations"] if op["operation_id"] == "findByTags")["parameters"][0]
        self.assertEqual((param["type"], param["items_type"], param["description"]), ("array", "string", "Tags to filter by"))
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params)
            return response([{"tags": [{"name": "dogs"}]}])
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"], "SELECT param_tags FROM pet_find_by_tags WHERE param_tags = 'dogs'")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(calls[0]["tags"], "dogs")
        self.assertEqual(result["result"]["rows"], [{"param_tags": "dogs"}])

    def test_double_quoted_text_reports_actionable_sql_error(self):
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", return_value=response([{"group": "Dogs"}])):
            eid = service.start("alice", self.source["id"], 'SELECT * FROM groups WHERE "group" = "Dogs"')
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "failed")
        self.assertIn('Coluna "Dogs" não encontrada', result["error"])
        self.assertIn("'Dogs'", result["error"])

    def test_documented_page_pagination_is_mapped_automatically(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/paged"] = {"get": {"operationId": "paged", "parameters": [
            {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
            {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 25}},
        ], "responses": api_response({"type": "array", "items": {"type": "object"}})}}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        dataset = next(item for item in source["datasets"] if item["operation_id"] == "paged")
        self.assertEqual(dataset["name"], "paged")
        self.assertEqual(dataset["pagination"]["mode"], "page")
        self.assertEqual(dataset["pagination"]["size"], 25)

    def test_required_paging_parameters_are_sent_without_sql_where(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/paged"] = {"get": {"operationId": "paged", "parameters": [
            {"name": "page", "in": "query", "required": True, "schema": {"type": "integer"}},
            {"name": "limit", "in": "query", "required": True, "schema": {"type": "integer", "default": 2}},
        ], "responses": api_response({"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer"}}}})}}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(dict(params))
            return response([{"id": 1}, {"id": 2}] if params["page"] == 1 else [{"id": 3}])
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"], "SELECT id FROM paged")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [{"id": 1}, {"id": 2}, {"id": 3}])
        self.assertEqual(calls, [{"page": 1, "limit": 2}, {"page": 2, "limit": 2}])

    def test_cursor_pagination_and_hash_path_parameter(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/clubs/{clubTag}/members"] = {"get": {
            "operationId": "clubMembers",
            "parameters": [
                {"name": "clubTag", "in": "path", "required": True, "schema": {"type": "string"}},
                {"name": "after", "in": "query", "schema": {"type": "string"}},
                {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 2}},
            ],
            "responses": api_response({"type": "object", "properties": {
                "items": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer"}}}},
                "paging": {"type": "object", "properties": {"cursors": {"type": "object", "properties": {
                    "after": {"type": "string"}
                }}}},
            }}),
        }}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        dataset = next(item for item in source["datasets"] if item["operation_id"] == "clubMembers")
        self.assertEqual(dataset["pagination"]["mode"], "cursor")
        self.assertEqual(dataset["data_path"], "items")
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append((url, dict(params)))
            if "after" not in params:
                return response({"items": [{"id": 1}, {"id": 2}], "paging": {"cursors": {"after": "next-page"}}})
            return response({"items": [{"id": 3}], "paging": {"cursors": {}}})
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"],
                                "SELECT id FROM clubs_by_club_tag_members WHERE clubTag = '#ABC'")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [{"id": 1}, {"id": 2}, {"id": 3}])
        self.assertEqual(calls, [
            ("https://example.com/clubs/%23ABC/members", {"limit": 2}),
            ("https://example.com/clubs/%23ABC/members", {"limit": 2, "after": "next-page"}),
        ])

    def test_existing_wrapped_list_becomes_rows_and_uses_cursor(self):
        brawler_spec = {"openapi": "3.0.3", "info": {"title": "Brawlers", "version": "1"},
                        "paths": {"/brawlers": {"get": {
                            "operationId": "getBrawlers",
                            "parameters": [
                                {"name": "after", "in": "query", "schema": {"type": "string"}},
                                {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                            ],
                            "responses": api_response({"type": "object", "properties": {
                                "items": {"type": "array", "items": {"type": "object", "properties": {
                                    "id": {"type": "integer"}, "name": {"type": "string"},
                                    "gadgets": {"type": "array", "items": {"type": "object", "properties": {
                                        "id": {"type": "integer"},
                                    }}},
                                }}},
                                "paging": {"type": "object", "properties": {"cursors": {"type": "object", "properties": {
                                    "after": {"type": "string"},
                                }}}},
                            }}),
                        }}}}
        with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
            created = self.catalog.create("alice", SourceInput(
                name="Brawlers", base_url="https://example.com", spec=brawler_spec,
                datasets=[{"name": "brawlers", "operation_id": "getBrawlers", "data_path": None,
                           "pagination": {"mode": "none"}}],
            ))
        self.assertEqual(created["datasets"][0]["data_path"], "items")
        self.assertEqual(created["datasets"][0]["pagination"]["mode"], "cursor")

        # Sources imported before wrapper inference are upgraded on the next list.
        legacy = __import__("copy").deepcopy(created)
        legacy["datasets"][0]["data_path"] = None
        legacy["datasets"][0]["pagination"]["mode"] = "none"
        self.catalog._write("alice", created["id"], legacy)
        mapped, changes = self.catalog.auto_map("alice", created["id"])
        self.assertEqual(changes["upgraded"], ["brawlers"])
        self.assertEqual(mapped["datasets"][0]["name"], "brawlers")
        self.assertEqual(mapped["datasets"][0]["data_path"], "items")
        self.assertIn("brawlers_gadgets", [item["name"] for item in public_source(mapped)["child_tables"]])

        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(dict(params))
            if "after" not in params:
                return response({"items": [{"id": 1, "name": "A", "gadgets": [{"id": 7}]},
                                           {"id": 2, "name": "B", "gadgets": []}],
                                 "paging": {"cursors": {"after": "page-2"}}})
            return response({"items": [{"id": 3, "name": "C", "gadgets": []}], "paging": {"cursors": {}}})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            frame, stats = extract(mapped, mapped["datasets"][0], {}, Event(), time.monotonic() + 5)
        self.assertEqual(frame["id"].tolist(), [1, 2, 3])
        self.assertEqual(stats["pages"], 2)
        self.assertEqual(calls, [{"limit": 100}, {"limit": 100, "after": "page-2"}])

        explicit_root = __import__("copy").deepcopy(mapped)
        explicit_root["datasets"][0]["data_path"] = "."
        explicit_root["datasets"][0]["pagination"]["mode"] = "none"
        self.catalog._write("alice", created["id"], explicit_root)
        preserved, changes = self.catalog.auto_map("alice", created["id"])
        self.assertEqual(changes["upgraded"], [])
        self.assertEqual(preserved["datasets"][0]["data_path"], ".")

    def test_documented_array_accepts_items_envelope(self):
        source = self.catalog.get("alice", self.source["id"])
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request",
                   return_value=response({"items": [{"group": "Dogs", "newField": "observed"}]})):
            eid = service.start("alice", source["id"], 'SELECT * FROM groups')
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [{"group": "Dogs", "newField": "observed"}])
        self.assertIn("newField", result["result"]["schema_warnings"][0])

    def test_nested_object_array_is_a_queryable_child_table_without_extra_gets(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/groups"]["get"]["responses"] = api_response({"type": "array", "items": {
            "type": "object", "properties": {
                "id": {"type": "integer"}, "name": {"type": "string"},
                "gadgets": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "integer"}, "name": {"type": "string"}
                }}},
            }
        }})
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        children = public_source(source)["child_tables"]
        self.assertEqual([child["name"] for child in children], ["groups_gadgets"])
        self.assertEqual([item["name"] for item in plan("SELECT name FROM groups_gadgets", source)], ["groups"])
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(url)
            return response([
                {"id": 1, "name": "A", "gadgets": [{"id": 10, "name": "Fast"}, {"id": 11, "name": "Slow"}]},
                {"id": 2, "name": "B", "gadgets": [{"id": 12, "name": "Wide"}]},
            ])
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"],
                                "SELECT b.name AS brawler, g.name AS gadget FROM groups b JOIN groups_gadgets g ON b.id = g.parent_id ORDER BY g.id")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [
            {"brawler": "A", "gadget": "Fast"},
            {"brawler": "A", "gadget": "Slow"},
            {"brawler": "B", "gadget": "Wide"},
        ])
        self.assertEqual(calls, ["https://example.com/groups"])
        preview = service.preview("alice", source["id"], "SELECT * FROM groups_gadgets")
        self.assertEqual(preview["child_tables"], ["groups_gadgets"])
        self.assertEqual(preview["endpoints"][0]["path"], "/groups")

    def test_child_rows_keep_parent_position_across_pages(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["components"]["schemas"]["Item"]["properties"]["gadgets"] = {
            "type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}}}
        }
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params["page"])
            if params["page"] == 1:
                return response({"items": [{"id": 1, "gadgets": [{"name": "A"}]},
                                           {"id": 2, "gadgets": [{"name": "B"}]}]})
            return response({"items": [{"id": 3, "gadgets": [{"name": "C"}]}]})
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"], "SELECT _parent_row, parent_id, name FROM items_gadgets ORDER BY _parent_row", True)
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [
            {"_parent_row": 0, "parent_id": 1, "name": "A"},
            {"_parent_row": 1, "parent_id": 2, "name": "B"},
            {"_parent_row": 2, "parent_id": 3, "name": "C"},
        ])
        self.assertEqual(calls, [1, 2])

    def test_simple_limit_reduces_page_size_and_complex_limit_does_not(self):
        service = LiveService(self.catalog)
        self.assertEqual(service.preview("alice", self.source["id"], "SELECT id FROM items LIMIT 1")["limit_pushdown"], 1)
        self.assertIsNone(service.preview("alice", self.source["id"], "SELECT id FROM items WHERE id = 1 LIMIT 1")["limit_pushdown"])
        self.assertIsNone(service.preview("alice", self.source["id"], "SELECT id FROM items ORDER BY id LIMIT 1")["limit_pushdown"])
        self.assertEqual(service.preview("alice", self.source["id"], "SELECT id FROM items LIMIT 1", reuse=True)["limit_pushdown"], 1)
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(dict(params))
            return response({"items": [{"id": 1, "group": "Dogs"}]})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", self.source["id"], "SELECT id FROM items LIMIT 1")
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["result"]["rows"], [{"id": 1}])
        self.assertEqual(calls, [{"page": 1, "limit": 1}])

    def test_complete_snapshot_reads_beyond_twenty_pages_and_reuses_all_rows(self):
        service = LiveService(self.catalog)
        calls = []
        def fake_request(adapter, url, params, limiter):
            page = params["page"]
            calls.append(page)
            return response({"items": [{"id": page * 2 - 1}, {"id": page * 2}]} if page <= 20 else {"items": []})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            first_id = service.start("alice", self.source["id"], "SELECT COUNT(*) AS total FROM items", True)
            for _ in range(200):
                first = service.get("alice", first_id)
                if first["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(first["status"], "completed", first["error"])
            self.assertEqual(first["result"]["rows"], [{"total": 40}])
            self.assertEqual(calls, list(range(1, 22)))
            cached_preview = service.preview("alice", self.source["id"], "SELECT id FROM items LIMIT 1", True)
            self.assertTrue(cached_preview["endpoints"][0]["cached"])
            self.assertIsNone(cached_preview["limit_pushdown"])
            restarted_service = LiveService(self.catalog)
            second_id = restarted_service.start("alice", self.source["id"], "SELECT SUM(id) AS total FROM items", True)
            for _ in range(200):
                second = restarted_service.get("alice", second_id)
                if second["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(second["status"], "completed", second["error"])
            self.assertEqual(second["result"]["rows"], [{"total": 820.0}])
            self.assertTrue(second["result"]["collection"][0]["reused"])
            self.assertEqual(calls, list(range(1, 22)))

    def test_limited_preview_does_not_cache_partial_rows_as_complete(self):
        service = LiveService(self.catalog)
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params["limit"])
            return response({"items": [{"id": n} for n in range(1, params["limit"] + 1)]})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            for limit in (1, 2):
                eid = service.start("alice", self.source["id"], f"SELECT id FROM items LIMIT {limit}", True)
                for _ in range(100):
                    result = service.get("alice", eid)
                    if result["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.05)
                self.assertEqual(result["status"], "completed", result["error"])
                self.assertEqual(len(result["result"]["rows"]), limit)
        self.assertEqual(calls, [1, 2])

    def test_failed_snapshot_resumes_from_last_saved_page(self):
        service = LiveService(self.catalog)
        calls = []
        fail_once = True
        def fake_request(adapter, url, params, limiter):
            nonlocal fail_once
            page = params["page"]
            calls.append(page)
            if page == 5 and fail_once:
                fail_once = False
                raise ValueError("falha temporária")
            return response({"items": [{"id": page * 2 - 1}, {"id": page * 2}]} if page <= 7 else {"items": []})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            first_id = service.start("alice", self.source["id"], "SELECT COUNT(*) AS total FROM items", True)
            for _ in range(200):
                first = service.get("alice", first_id)
                if first["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(first["status"], "failed")
            second_id = service.start("alice", self.source["id"], "SELECT COUNT(*) AS total FROM items", True)
            for _ in range(200):
                second = service.get("alice", second_id)
                if second["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(second["status"], "completed", second["error"])
            self.assertEqual(second["result"]["rows"], [{"total": 14}])
            self.assertEqual(calls, [1, 2, 3, 4, 5, 5, 6, 7, 8])
            self.assertTrue(second["result"]["collection"][0]["resumed"])

    def test_complete_pages_survive_failure_before_sql_table_is_built(self):
        service = LiveService(self.catalog)
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params["page"])
            return response({"items": [{"id": 1}, {"id": 2}]} if params["page"] == 1 else {"items": []})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            with patch("core.live_api.service.Snapshot.materialize", side_effect=RuntimeError("interrupted")):
                first_id = service.start("alice", self.source["id"], "SELECT COUNT(*) AS total FROM items", True)
                for _ in range(100):
                    first = service.get("alice", first_id)
                    if first["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.05)
            self.assertEqual(first["status"], "failed")
            second_id = service.start("alice", self.source["id"], "SELECT COUNT(*) AS total FROM items", True)
            for _ in range(100):
                second = service.get("alice", second_id)
                if second["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(second["status"], "completed", second["error"])
            self.assertEqual(second["result"]["rows"], [{"total": 2}])
            self.assertEqual(calls, [1, 2])

    def test_ssrf_private_host_rejected(self):
        with self.assertRaises(ValueError):
            public_https_url("https://127.0.0.1/private")

    def test_validated_ip_is_the_connection_target(self):
        from unittest.mock import Mock
        dns = [(2, 1, 6, "", ("93.184.215.14", 443))]
        raw = Mock(status=200, headers={"Content-Type": "application/json"})
        raw.stream.return_value = iter([b'{"ok": true}'])
        pool = Mock()
        pool.urlopen.return_value = raw
        with patch("core.live_api.http.socket.getaddrinfo", return_value=dns) as lookup, \
             patch("core.live_api.http.urllib3.HTTPSConnectionPool", return_value=pool) as factory:
            result = pinned_https_get("https://example.com/items", params={"page": 2})
        self.assertEqual(result.json(), {"ok": True})
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(factory.call_args.args[0], "93.184.215.14")
        self.assertEqual(factory.call_args.kwargs["server_hostname"], "example.com")
        self.assertEqual(pool.urlopen.call_args.args[1], "/items?page=2")

    def test_unlisted_environment_secret_cannot_be_forwarded(self):
        candidate = self.input.model_copy(update={"auth": {"kind": "api_key", "key_env": "SERVER_SECRET"}})
        with patch.dict("os.environ", {"SERVER_SECRET": "private", "LIVE_API_ALLOWED_SECRET_ENVS": ""}), \
             patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
            with self.assertRaisesRegex(ValueError, "não autorizada"):
                self.catalog.create("alice", candidate)

    def test_oauth_client_credentials_uses_pinned_token_and_bearer_header(self):
        import copy
        auth = {"kind": "oauth2_client_credentials", "client_id_env": "LIVE_CLIENT_ID",
                "client_secret_env": "LIVE_CLIENT_SECRET", "token_url_env": "LIVE_TOKEN_URL",
                "scope_env": "LIVE_SCOPE"}
        source = copy.deepcopy(self.source)
        source["auth"] = auth
        calls = []
        def api_get(url, **kwargs):
            calls.append(kwargs["headers"].get("Authorization"))
            return response([{"group": "a"}])
        env = {"LIVE_API_ALLOWED_SECRET_ENVS": "LIVE_CLIENT_ID,LIVE_CLIENT_SECRET,LIVE_TOKEN_URL,LIVE_SCOPE",
               "LIVE_CLIENT_ID": "client", "LIVE_CLIENT_SECRET": "secret",
               "LIVE_TOKEN_URL": "https://login.example.com/token", "LIVE_SCOPE": "read"}
        with patch.dict("os.environ", env), \
             patch("core.live_api.service.public_address", return_value=("login.example.com", 443, "93.184.215.14")), \
             patch("core.live_api.service.pinned_https_post", return_value=response({"access_token": "fixture-token", "expires_in": 3600})) as token_post, \
             patch("core.live_api.service._safe_http_get", side_effect=api_get):
            frame, _ = extract(source, source["datasets"][1], {}, Event(), time.monotonic() + 5)
        self.assertEqual(len(frame), 1)
        self.assertEqual(token_post.call_count, 1)
        self.assertEqual(calls, ["Bearer fixture-token"])

    def test_short_lived_oauth_token_is_reused_within_its_validity(self):
        posts = []

        def post(url, **kwargs):
            posts.append((url, kwargs))
            return response({"access_token": "short-token", "expires_in": 60})

        client = ClientCredentialsClient("https://login.example.com/token", "client", "secret", "read", http_post=post)
        self.assertEqual(client.ensure_access_token(), "short-token")
        self.assertEqual(client.ensure_access_token(), "short-token")
        self.assertEqual(len(posts), 1)

    def test_tenant_oauth_refreshes_token_and_queries_with_bearer(self):
        import copy
        import json
        root = Path(self.temp.name)
        config = root / "tenants" / "LOJAJUNTOS" / "config"
        config.mkdir(parents=True)
        (config / ".env").write_text(
            "API_BASE_URL=https://example.com/\n"
            "OAUTH_CLIENT_ID=fixture-client\nOAUTH_CLIENT_SECRET=fixture-secret\n"
            "OAUTH_TOKEN_URL=https://login.example.com/token\n"
            "OAUTH_REDIRECT_URI=https://example.com/callback\n",
            encoding="utf-8",
        )
        cache = root / ".secrets" / "oauth2_tokens_fixture-client.json"
        cache.parent.mkdir()
        cache.write_text(json.dumps({"access_token": "expired", "refresh_token": "refresh-me", "expires_at": 0}))
        source = copy.deepcopy(self.source)
        source["tenant_id"] = "LOJAJUNTOS"
        source["auth"] = {"kind": "oauth2_generic"}
        headers = []

        def api_get(url, **kwargs):
            headers.append(kwargs["headers"]["Authorization"])
            return response([{"group": "a"}])

        with patch("core.live_api.tenant_oauth.ROOT_DIR", root), \
             patch("core.live_api.tenant_oauth.public_address", return_value=("login.example.com", 443, "93.184.215.14")), \
             patch("core.live_api.tenant_oauth.pinned_https_post", return_value=response(
                 {"access_token": "new-token", "refresh_token": "new-refresh", "expires_in": 3600}
             )) as token_post, \
             patch("core.live_api.service._safe_http_get", side_effect=api_get):
            frame, _ = extract(source, source["datasets"][1], {}, Event(), time.monotonic() + 5)
        self.assertEqual(len(frame), 1)
        self.assertEqual(headers, ["Bearer new-token"])
        self.assertEqual(token_post.call_count, 1)
        self.assertEqual(token_post.call_args.kwargs["data"]["grant_type"], "refresh_token")
        self.assertIsInstance(token_post.call_args.kwargs["auth"], requests.auth.HTTPBasicAuth)
        self.assertEqual(json.loads(cache.read_text())["refresh_token"], "new-refresh")

    def test_existing_oauth_client_still_uses_default_post(self):
        import json
        cache = Path(self.temp.name) / "tokens.json"
        cache.write_text(json.dumps({"access_token": "expired", "refresh_token": "refresh-me", "expires_at": 0}))
        client = OAuth2Client("https://login.example.com/token", "client", "secret", "redirect", cache_path=cache)
        with patch("core.auth.oauth2_client.requests.post", return_value=response(
            {"access_token": "new-token", "refresh_token": "new-refresh", "expires_in": 3600}
        )) as post:
            self.assertEqual(client.ensure_access_token(), "new-token")
        self.assertEqual(post.call_count, 1)

    def test_tenant_oauth_rejects_other_api_base(self):
        from core.live_api.tenant_oauth import tenant_oauth_settings
        root = Path(self.temp.name)
        config = root / "tenants" / "LOJAJUNTOS" / "config"
        config.mkdir(parents=True)
        (config / ".env").write_text("API_BASE_URL=https://api.bling.com.br/Api/v3/\n")
        with patch("core.live_api.tenant_oauth.ROOT_DIR", root):
            with self.assertRaisesRegex(ValueError, "deve coincidir"):
                tenant_oauth_settings("LOJAJUNTOS", "https://other.example.com")

    def test_tenant_oauth_uses_configured_persistent_paths(self):
        from core.live_api.tenant_oauth import tenant_oauth_settings
        root = Path(self.temp.name)
        tenants = root / "persistent" / "tenants"
        secrets = root / "persistent" / "secrets"
        config = tenants / "LOJAJUNTOS" / "config"
        config.mkdir(parents=True)
        (config / ".env").write_text(
            "API_BASE_URL=https://api.example.com/\n"
            "OAUTH_CLIENT_ID=fixture-client\nOAUTH_CLIENT_SECRET=fixture-secret\n"
            "OAUTH_TOKEN_URL=https://login.example.com/token\n"
            "OAUTH_REDIRECT_URI=https://example.com/callback\n",
            encoding="utf-8",
        )
        with patch.dict("os.environ", {
            "LIVE_API_TENANTS_DIR": str(tenants),
            "LIVE_API_SECRETS_DIR": str(secrets),
        }):
            values, cache = tenant_oauth_settings("LOJAJUNTOS", "https://api.example.com")
        self.assertEqual(values["OAUTH_CLIENT_ID"], "fixture-client")
        self.assertEqual(cache, secrets / "oauth2_tokens_fixture-client.json")

    def test_portuguese_page_parameters_are_mapped_automatically(self):
        spec = {
            "openapi": "3.0.3", "info": {"title": "Paginada", "version": "1"},
            "paths": {"/produtos": {"get": {
                "operationId": "listarProdutos",
                "parameters": [
                    {"name": "pagina", "in": "query", "schema": {"type": "integer"}},
                    {"name": "limite", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": api_response({"type": "object", "properties": {
                    "data": {"type": "array", "items": {"type": "object", "properties": {
                        "id": {"type": "integer"}}}},
                }}),
            }}},
        }
        mapped, skipped = suggested_datasets(operations(spec))
        self.assertFalse(skipped)
        self.assertEqual(len(mapped), 1)
        self.assertEqual(mapped[0].data_path, "data")
        self.assertEqual(mapped[0].pagination.mode, "page")
        self.assertEqual(mapped[0].pagination.page_param, "pagina")
        self.assertEqual(mapped[0].pagination.size_param, "limite")

    def test_allof_records_are_mapped_and_documented(self):
        from core.live_api.children import declared_columns
        spec = {
            "openapi": "3.0.3", "info": {"title": "Composto", "version": "1"},
            "paths": {"/pedidos": {"get": {
                "operationId": "listarPedidos",
                "responses": api_response({"type": "object", "properties": {
                    "data": {"type": "array", "items": {"allOf": [
                        {"type": "object", "properties": {
                            "id": {"type": "integer"}, "numero": {"type": "string"}}}
                    ]}},
                }}),
            }}},
        }
        ops = operations(spec)
        mapped, skipped = suggested_datasets(ops)
        self.assertFalse(skipped)
        self.assertEqual(mapped[0].data_path, "data")
        columns, _ = declared_columns({"operations": ops}, mapped[0].model_dump())
        self.assertEqual(columns, {"id", "numero"})

    def test_expired_snapshot_is_pruned(self):
        import os
        import json
        folder = source_folder(Path(self.temp.name), "alice", self.source["id"]) / ("a" * 32)
        folder.mkdir(parents=True)
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps({"complete": True}))
        old = time.time() - 9 * 86400
        os.utime(manifest, (old, old))
        prune_source_snapshots(Path(self.temp.name), "alice", self.source["id"])
        self.assertFalse(folder.exists())

    def test_refresh_releases_previous_database_quota(self):
        snapshot = Snapshot(Path(self.temp.name), "alice", self.source, self.source["datasets"][0], {})
        snapshot.folder.mkdir(parents=True)
        older = snapshot.folder / "d-old.duckdb"
        older.write_bytes(b"old database")
        snapshot.state = {"pages": 1, "records": 1, "complete": True, "offsets": {},
                          "database_file": older.name}
        snapshot._write_manifest()
        snapshot.prepare(refresh=True)
        self.assertFalse(older.exists())
        self.assertEqual(snapshot.state["pages"], 0)

    def test_adapter_auth_retry_and_rate_configuration(self):
        outcomes = [response({"error": "later"}), response({"ok": True})]
        outcomes[0].status_code = 503
        with patch.dict("os.environ", {"TEST_LIVE_KEY": "secret-test-key", "API_MAX_RETRIES": "2", "API_BACKOFF_BASE": "0"}):
            adapter = APISourceAdapter(endpoint="/items", base_url="https://example.com", auth={"kind": "api_key", "key_env": "TEST_LIVE_KEY", "header_name": "X-Test"}, requests_per_minute=120, _http_get=lambda *args, **kwargs: outcomes.pop(0))
            self.assertEqual(adapter._get_headers()["X-Test"], "secret-test-key")
            self.assertEqual(adapter._main_rate_limiter.period_seconds, .5)
            with patch("core.adapters.api_adapter.time.sleep"):
                self.assertTrue(adapter._make_request(adapter.full_endpoint_url, {}, adapter._main_rate_limiter).json()["ok"])

    def test_legacy_adapter_environment_base_url(self):
        with patch.dict("os.environ", {"API_BASE_URL": "https://legacy.example.com"}):
            adapter = APISourceAdapter(endpoint="/items", auth={"kind": "none"}, requests_per_minute=None,
                                       _http_get=lambda *args, **kwargs: response([{"id": 1}, {"id": 2}]))
            self.assertEqual(adapter.full_endpoint_url, "https://legacy.example.com/items")
            self.assertEqual(adapter.extract_raw(), [{"id": 1}, {"id": 2}])

    def test_sql_plan_and_rejection(self):
        sql = "WITH x AS (SELECT * FROM items) SELECT x.group, COUNT(*) FROM x JOIN groups g ON x.group=g.group GROUP BY x.group"
        self.assertEqual({d["name"] for d in plan(sql, self.source)}, {"items", "groups"})
        for statement in ["DELETE FROM items", "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM unknown", "ATTACH '/tmp/x'", "SELECT * FROM items; DROP TABLE items"]:
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                plan(statement, self.source)

    def test_common_sql_operators_are_not_rejected_as_functions(self):
        examples = [
            "SELECT * FROM items WHERE id = 4 AND group = 'a'",
            "SELECT * FROM items WHERE id = 4 OR group = 'a'",
            "SELECT group, COUNT(*) FROM items WHERE NOT (id = 0) GROUP BY group HAVING COUNT(*) > 1 ORDER BY group",
            "SELECT * FROM items WHERE group IN ('a', 'b') AND id IS NOT NULL ORDER BY id DESC",
        ]
        for sql in examples:
            with self.subTest(sql=sql):
                self.assertEqual([item["name"] for item in plan(sql, self.source)], ["items"])

    def test_pet_status_and_nested_category_filter(self):
        updated = __import__("copy").deepcopy(SPEC)
        updated["paths"]["/pet/findByStatus"] = {"get": {
            "operationId": "findPetsByStatus",
            "parameters": [{"name": "status", "in": "query", "required": True, "schema": {"type": "string", "default": "available", "enum": ["available", "pending", "sold"]}}],
            "responses": api_response({"type": "array", "items": {"type": "object", "properties": {"category": {"type": "object", "properties": {"id": {"type": "integer"}}}, "status": {"type": "string"}}}}),
        }}
        source, _ = self.catalog.sync("alice", self.source["id"], updated)
        dataset = next(item for item in source["datasets"] if item["operation_id"] == "findPetsByStatus")
        sql = f"SELECT category_id FROM {dataset['name']} WHERE status = 'available' AND category_id = 4"
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params)
            return response([{"status": "available", "category": {"id": 4}}, {"status": "available", "category": {"id": 5}}])
        service = LiveService(self.catalog)
        preview = service.preview("alice", source["id"], sql)
        self.assertEqual(preview["endpoints"][0]["http_parameters"], ["status"])
        self.assertEqual(preview["endpoints"][0]["missing_required"], [])
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", source["id"], sql)
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(calls[0]["status"], "available")
        self.assertEqual(result["result"]["rows"], [{"category_id": 4}])

    def test_spec_url_http_error_explains_wrong_documentation_url(self):
        missing = requests.Response()
        missing.status_code = 404
        with patch("core.live_api.catalog.pinned_https_get", return_value=missing):
            with self.assertRaisesRegex(ValueError, "HTTP 404.*OpenAPI"):
                fetch_spec("https://example.com/api/v3")

    def test_bling_reference_page_resolves_current_openapi_asset(self):
        def content_response(body):
            result = requests.Response()
            result.status_code = 200
            result._content = body.encode("utf-8")
            return result

        html = content_response('<script src="/build/assets/reference-current123.js"></script>')
        script = content_response('new URL("/build/assets/openapi-current456.json", import.meta.url)')
        spec = content_response(__import__("json").dumps(SPEC))
        with patch("core.live_api.catalog.pinned_https_get", side_effect=[html, script, spec]) as get:
            parsed = fetch_spec("https://developer.bling.com.br/referencia")
        self.assertEqual(parsed["info"]["title"], "Fixture")
        self.assertEqual(get.call_args_list[-1].args[0],
                         "https://developer.bling.com.br/build/assets/openapi-current456.json")

    def test_path_pagination_and_complete_failure(self):
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append((url, dict(params)))
            if url.endswith("/items/42"):
                return response({"id": 42, "group": "a"})
            return response({"items": [{"id": 1}, {"id": 2}]} if params["page"] == 1 else {"items": [{"id": 3}]})
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            frame, stats = extract(self.source, self.source["datasets"][0], {}, Event(), time.monotonic() + 5)
            self.assertEqual(len(frame), 3)
            self.assertEqual(stats["pages"], 2)
            detail, _ = extract(self.source, self.source["datasets"][2], {"item_detail": {"path": {"id": "42"}}}, Event(), time.monotonic() + 5)
            self.assertEqual(detail.iloc[0]["id"], 42)
            with self.assertRaises(ValueError):
                extract(self.source, self.source["datasets"][2], {}, Event(), time.monotonic() + 5)
            with self.assertRaises(ValueError):
                extract(self.source, self.source["datasets"][0], {}, Event(), time.monotonic() - 1)
            with self.assertRaises(ValueError):
                extract(self.source, self.source["datasets"][0], {}, Event(), time.monotonic() + 5, budget={"remaining": 0})
        self.assertEqual(calls[0][1]["limit"], 2)

    def test_where_binds_http_parameters_and_preserves_local_filter(self):
        detail = self.source["datasets"][2]
        sql = "SELECT id FROM item_detail WHERE id = 42"
        bound = bind_sql_parameters(sql, self.source, [detail], {})
        self.assertEqual(bound["item_detail"]["path"]["id"], 42)
        items = self.source["datasets"][0]
        bound = bind_sql_parameters("SELECT id FROM items WHERE group = 'a'", self.source, [items], {})
        self.assertEqual(bound["items"]["query"]["group"], "a")
        required_source = __import__("copy").deepcopy(self.source)
        next(op for op in required_source["operations"] if op["operation_id"] == "listItems")["parameters"][0]["required"] = True
        with self.assertRaisesRegex(ValueError, "Preencha no WHERE"):
            bind_sql_parameters("-- informe o valor\nSELECT * FROM items WHERE group = ''", required_source, [items], {})
        self.assertEqual(bind_sql_parameters("SELECT * FROM items WHERE group = 'a' OR group = 'b'", self.source, [items], {}), {})
        self.assertEqual(bind_sql_parameters("WITH x AS (SELECT * FROM items) SELECT * FROM x WHERE group = 'a'", self.source, [items], {}), {})
        with self.assertRaises(ValueError):
            bind_sql_parameters("SELECT * FROM item_detail WHERE id = ''", self.source, [detail], {})
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append((url, dict(params)))
            return response({"id": 42, "group": "a"})
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", self.source["id"], sql)
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertTrue(calls[0][0].endswith("/items/42"))
        self.assertEqual(result["result"]["rows"], [{"id": 42}])

    def test_join_cte_where_and_sessions(self):
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(url)
            if url.endswith("/items"):
                return response({"items": [{"id": 1, "group": "a"}, {"id": 2, "group": "a"}]} if params["page"] == 1 else {"items": []})
            return response([{"group": "a"}])
        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            eid = service.start("alice", self.source["id"], "WITH t AS (SELECT * FROM items WHERE id >= 1) SELECT g.group, COUNT(*) AS n FROM t JOIN groups g ON t.group=g.group GROUP BY g.group", True)
            for _ in range(100):
                result = service.get("alice", eid)
                if result["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(result["status"], "completed", result["error"])
            self.assertEqual(result["result"]["rows"][0]["n"], 2)
            self.assertTrue(result["result"]["complete"])
            self.assertIsNone(service.get("bob", eid))
            self.assertNotIn(("bob", self.source["id"]), service.sessions)
            request_count = len(calls)
            second_id = service.start("alice", self.source["id"], "SELECT id FROM items WHERE id = 1", True, {"items": {"path": {}, "query": {}}})
            for _ in range(100):
                second = service.get("alice", second_id)
                if second["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(second["status"], "completed", second["error"])
            # Different parameter shape from the first execution safely refetches.
            self.assertGreater(len(calls), request_count)
            request_count = len(calls)
            third_id = service.start("alice", self.source["id"], "SELECT id FROM items WHERE id = 1", True, {"items": {"path": {}, "query": {}}})
            for _ in range(100):
                third = service.get("alice", third_id)
                if third["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(third["status"], "completed", third["error"])
            self.assertEqual(len(calls), request_count)
            self.assertTrue(third["result"]["collection"][0]["reused"])
            service.close_session("alice", self.source["id"])
            self.assertNotIn(("alice", self.source["id"]), service.sessions)
            fourth_id = service.start("alice", self.source["id"], "SELECT id FROM items WHERE id = 1", True, {"items": {"path": {}, "query": {}}})
            for _ in range(100):
                fourth = service.get("alice", fourth_id)
                if fourth["status"] not in {"queued", "running"}:
                    break
                time.sleep(.05)
            self.assertEqual(fourth["status"], "completed", fourth["error"])
            self.assertGreater(len(calls), request_count)


if __name__ == "__main__":
    unittest.main()
