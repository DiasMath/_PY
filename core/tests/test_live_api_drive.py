"""Recovery tests for the Drive-backed catalog and page checkpoints."""

import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

import duckdb

from core.live_api.catalog import Catalog, SourceInput
from core.live_api.snapshots import Snapshot, clear_source_snapshots
from core.live_api.service import LiveService
from core.tests.test_live_api import SPEC, response


class MemoryDrive:
    def __init__(self):
        self.files = {}

    def names(self, prefix):
        return [name for name in self.files if name.startswith(prefix)]

    def read(self, artifact):
        return self.files.get(artifact)

    def write(self, artifact, content):
        self.files[artifact] = content

    def delete_prefix(self, prefix):
        for name in list(self.files):
            if name.startswith(prefix):
                del self.files[name]


class DriveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.first = tempfile.TemporaryDirectory()
        self.second = tempfile.TemporaryDirectory()
        self.drive = MemoryDrive()
        self.catalog = Catalog(Path(self.first.name), self.drive)
        source = SourceInput(name="Fixture", base_url="https://example.com", spec=SPEC,
                             datasets=[{"name": "items", "operation_id": "listItems", "data_path": "items",
                                        "pagination": {"mode": "page", "size": 2, "page_param": "page", "size_param": "limit"}}])
        with patch("core.live_api.catalog.public_https_url", return_value="https://example.com"):
            self.source = self.catalog.create("alice", source)

    def tearDown(self):
        self.first.cleanup()
        self.second.cleanup()

    def test_catalog_survives_empty_local_directory(self):
        restored = Catalog(Path(self.second.name), self.drive)
        sources = restored.list("alice")
        self.assertEqual([self.source["id"]], [item["id"] for item in sources])
        self.assertEqual("Fixture", restored.get("alice", self.source["id"])["name"])
        self.assertEqual([], restored.list("bob"))

    def test_pages_survive_empty_local_directory(self):
        dataset = self.source["datasets"][0]
        original = Snapshot(Path(self.first.name), "alice", self.source, dataset, {}, self.drive)
        original.prepare()
        original.append_page([{"id": 1, "group": "friendly"}],
                             {"pages": 1, "records": 1, "cursor": None, "seen_cursors": [],
                              "reported_total": 1, "complete": True}, self.source, dataset, {}, [])
        recovered = Snapshot(Path(self.second.name), "alice", self.source, dataset, {}, self.drive)
        self.assertTrue(recovered.state["collection_complete"])
        recovered.prepare()
        path = recovered.materialize(self.source, dataset, [])
        with duckdb.connect(str(path), read_only=True) as connection:
            self.assertEqual([(1, "friendly")], connection.execute("SELECT id, \"group\" FROM data").fetchall())
        clear_source_snapshots(Path(self.second.name), "alice", self.source["id"], self.drive)
        self.assertFalse(any(name.startswith("snapshot-") for name in self.drive.files))

    def test_collect_page_returns_bounded_pages_for_browser_sql(self):
        calls = []
        def fake_request(adapter, url, params, limiter):
            calls.append(params["page"])
            if params["page"] == 1:
                return response({"items": [{"id": 1, "group": "a"}, {"id": 2, "group": "b"}]})
            return response({"items": [{"id": 3, "group": "c"}]})

        service = LiveService(self.catalog)
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", fake_request):
            first = service.collect_page("alice", self.source["id"], "SELECT COUNT(*) FROM items", "items")
            second = service.collect_page("alice", self.source["id"], "SELECT COUNT(*) FROM items", "items",
                                          checkpoint=first["checkpoint"])
        self.assertEqual([row["id"] for row in first["rows"]], [1, 2])
        self.assertFalse(first["complete"])
        self.assertEqual([row["id"] for row in second["rows"]], [3])
        self.assertTrue(second["complete"])
        self.assertEqual(second["records"], 3)
        restored = LiveService(Catalog(Path(self.second.name), self.drive))
        with patch("core.adapters.api_adapter.APISourceAdapter._make_request", side_effect=AssertionError("API called during replay")):
            replay_first = restored.collect_page("alice", self.source["id"], "SELECT COUNT(*) FROM items", "items", reuse=True)
            replay_second = restored.collect_page("alice", self.source["id"], "SELECT COUNT(*) FROM items", "items",
                                                  checkpoint=replay_first["checkpoint"], reuse=True)
        self.assertEqual([1, 2], [row["id"] for row in replay_first["rows"]])
        self.assertEqual([3], [row["id"] for row in replay_second["rows"]])
        self.assertTrue(replay_second["complete"])
        self.assertEqual([1, 2], calls)

    def test_tenant_oauth_tokens_survive_restart_and_refresh(self):
        from core.live_api.tenant_oauth import tenant_oauth_client
        config = Path(self.first.name) / "tenants" / "SHOP" / "config" / ".env"
        config.parent.mkdir(parents=True)
        config.write_text("API_BASE_URL=https://example.com/\nOAUTH_CLIENT_ID=shop-client\n"
                          "OAUTH_CLIENT_SECRET=secret\nOAUTH_TOKEN_URL=https://login.example.com/token\n"
                          "OAUTH_REDIRECT_URI=https://example.com/callback\n", encoding="utf-8")
        cache = Path(self.first.name) / ".secrets" / "oauth2_tokens_shop-client.json"
        cache.parent.mkdir()
        cache.write_text(json.dumps({"access_token": "expired", "refresh_token": "old-refresh", "expires_at": 0}))
        with patch("core.live_api.tenant_oauth.configured_store", return_value=self.drive), \
             patch("core.live_api.tenant_oauth.ROOT_DIR", Path(self.first.name)), \
             patch("core.live_api.tenant_oauth.public_address"), \
             patch("core.live_api.tenant_oauth.pinned_https_post", return_value=response(
                 {"access_token": "fresh", "refresh_token": "new-refresh", "expires_in": 3600})):
            self.assertEqual(tenant_oauth_client("SHOP", "https://example.com").ensure_access_token(), "fresh")
        with patch("core.live_api.tenant_oauth.configured_store", return_value=self.drive), \
             patch("core.live_api.tenant_oauth.ROOT_DIR", Path(self.second.name)), \
             patch("core.live_api.tenant_oauth.public_address"):
            restored = tenant_oauth_client("SHOP", "https://example.com")
            self.assertEqual(restored.ensure_access_token(), "fresh")
