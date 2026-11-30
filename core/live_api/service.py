from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
import re
from threading import Event, Lock, Timer
import time
from uuid import uuid4
from urllib.parse import quote

import duckdb
import pandas as pd
import requests
from cryptography.fernet import InvalidToken
from sqlglot import exp, parse

from core.adapters.api_adapter import APISourceAdapter
from core.errors.exceptions import AuthenticationError, ConfigurationError, DataExtractionError
from core.live_api.catalog import Catalog, api_key_value, validate_auth_envs
from core.live_api.http import get as pinned_https_get, post as pinned_https_post, public_address
from core.live_api.tenant_oauth import tenant_oauth_client
from core.auth.client_credentials_client import ClientCredentialsClient
from core.live_api.children import child_frame, child_tables, declared_columns
from core.live_api.snapshots import Snapshot, clear_source_snapshots, prune_source_snapshots, quote_ident


MAX_PAGES = int(os.getenv("LIVE_API_MAX_PAGES", "20"))
MAX_TOTAL_PAGES = int(os.getenv("LIVE_API_MAX_TOTAL_PAGES", "40"))
MAX_RECORDS = int(os.getenv("LIVE_API_MAX_RECORDS", "50000"))
MAX_RESULTS = int(os.getenv("LIVE_API_MAX_RESULTS", "10000"))
MAX_SECONDS = int(os.getenv("LIVE_API_MAX_SECONDS", "90"))
MAX_SNAPSHOT_SECONDS = int(os.getenv("LIVE_API_MAX_SNAPSHOT_SECONDS", "3600"))
MAX_SNAPSHOT_PAGES = int(os.getenv("LIVE_API_MAX_SNAPSHOT_PAGES", "100000"))


def execution_error(exc: Exception) -> str:
    if isinstance(exc, InvalidToken):
        return "A chave desta conexão não pode ser lida com a chave interna atual. Edite a conexão e informe uma nova API Key."
    if isinstance(exc, AuthenticationError):
        return "Falha na autenticação OAuth2. Confira as credenciais do tenant ou reautorize a conexão."
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, ConfigurationError) and "API Key" in str(exc):
        return "API Key não configurada no backend. Confira a conexão e a variável de ambiente informada."
    if isinstance(exc, DataExtractionError) and isinstance(exc.__cause__, requests.RequestException):
        cause = exc.__cause__
        response = cause.response if isinstance(cause, requests.HTTPError) else None
        if response is not None:
            status = response.status_code
            if status in {401, 403}:
                return (f"A API recusou a autenticação (HTTP {status}). "
                        "Confira a chave, o nome do header e o prefixo configurados.")
            if status == 404:
                return "A rota da API não foi encontrada (HTTP 404). Confira a URL base e sincronize a OpenAPI."
            if status == 429:
                return "A API limitou as requisições (HTTP 429). Aguarde e execute novamente."
            if 500 <= status < 600:
                return f"A API externa falhou (HTTP {status}). Tente novamente quando o serviço estiver disponível."
            return f"A API externa recusou a requisição (HTTP {status}). Confira os parâmetros do endpoint."
        return "Falha de rede ao consultar a API externa. Confira a URL e a conectividade do serviço."
    if isinstance(exc, duckdb.BinderException):
        match = re.search(r'Referenced column "([^"\n]{1,128})" not found', str(exc))
        if match:
            name = match.group(1)
            return (f'Coluna "{name}" não encontrada. Se {name} é um valor de texto, '
                    f"use aspas simples: '{name}'. Nenhum resultado parcial foi retornado")
        return "Erro SQL: " + str(exc).splitlines()[0]
    if isinstance(exc, (duckdb.ParserException, duckdb.CatalogException)):
        return "Erro SQL: " + str(exc).splitlines()[0]
    return "Falha na extração ou execução SQL; nenhum resultado parcial foi retornado"


SESSION_TTL = 1800
ALLOWED_FUNCTIONS = {"COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "NULLIF", "ABS", "ROUND", "LOWER", "UPPER", "TRIM", "CAST", "TRY_CAST", "DATE_TRUNC", "EXTRACT", "LENGTH", "SUBSTRING", "CONCAT", "IF", "CASE", "ROW_NUMBER"}


def plan(sql: str, source: dict) -> list[dict]:
    if len(sql) > 100_000:
        raise ValueError("SQL excede 100 KB")
    try:
        statements = parse(sql, read="duckdb")
    except Exception as exc:
        raise ValueError("SQL inválido") from exc
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ValueError("Live SQL aceita uma única consulta SELECT")
    tree = statements[0]
    # Query plan is deliberately conservative. DuckDB also has external access disabled.
    for node in tree.walk():
        if isinstance(node, (exp.Command, exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Copy, exp.Attach, exp.Set, exp.Pragma)):
            raise ValueError("Comando SQL não permitido")
        if isinstance(node, exp.Func) and not isinstance(node, (exp.And, exp.Or, exp.Not)):
            name = node.sql_name().upper()
            if name not in ALLOWED_FUNCTIONS:
                raise ValueError(f"Função SQL não permitida: {name}")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    available = {d["name"].lower(): d for d in source["datasets"]}
    parents = {d["name"]: d for d in source["datasets"]}
    available.update({child["name"].lower(): parents[child["parent_dataset"]] for child in child_tables(source)})
    datasets = []
    seen = set()
    for table in tree.find_all(exp.Table):
        if table.db or table.catalog:
            raise ValueError("Nomes qualificados não são permitidos")
        name = table.name.lower()
        if name in ctes:
            continue
        if name not in available:
            raise ValueError(f"Dataset não cadastrado: {table.name}")
        parent = available[name]
        if parent["name"].lower() not in seen:
            datasets.append(parent)
            seen.add(parent["name"].lower())
    if not datasets:
        raise ValueError("A consulta precisa referenciar um dataset")
    return datasets


def safe_row_limit(sql: str, datasets: list[dict], requested_children: list[dict]) -> int | None:
    """Only an unfiltered, unordered, single-table SELECT can stop collection early."""
    tree = parse(sql, read="duckdb")[0]
    if not isinstance(tree, exp.Select) or len(datasets) != 1 or requested_children:
        return None
    if any(tree.args.get(key) for key in ("where", "joins", "group", "having", "order", "distinct", "offset", "qualify", "with_")):
        return None
    if not isinstance((tree.args.get("from_") or exp.From()).this, exp.Table):
        return None
    if any(isinstance(node, (exp.AggFunc, exp.Window, exp.Select)) for node in tree.walk() if node is not tree):
        return None
    limit = tree.args.get("limit")
    literal = limit.expression if limit else None
    if not isinstance(literal, exp.Literal) or not literal.this.isdigit():
        return None
    value = int(literal.this)
    return value if 0 < value <= MAX_RESULTS else None


def bind_sql_parameters(sql: str, source: dict, datasets: list[dict], supplied: dict) -> dict:
    """Bind literal equality predicates to documented HTTP parameters.

    The SQL predicate is left intact so DuckDB still verifies the returned data.
    OR, expressions, and ambiguous dataset matches are never pushed to HTTP.
    """
    tree = parse(sql, read="duckdb")[0]
    bound = deepcopy(supplied)
    by_name = {dataset["name"].lower(): dataset for dataset in datasets}
    child_parents = {child["name"].lower(): child["parent_dataset"].lower() for child in child_tables(source)}
    operations_by_id = {op["operation_id"]: op for op in source["operations"]}

    def equalities(node):
        if isinstance(node, exp.And):
            yield from equalities(node.left)
            yield from equalities(node.right)
        elif isinstance(node, exp.EQ):
            yield node

    for select in tree.find_all(exp.Select):
        where = select.args.get("where")
        if where is None:
            continue
        tables = []
        from_clause = select.args.get("from_")
        if from_clause is not None and isinstance(from_clause.this, exp.Table):
            tables.append(from_clause.this)
        tables.extend(join.this for join in select.args.get("joins", []) if isinstance(join.this, exp.Table))
        aliases = {table.alias_or_name.lower(): child_parents.get(table.name.lower(), table.name.lower())
                   for table in tables if child_parents.get(table.name.lower(), table.name.lower()) in by_name}
        scope_names = set(aliases.values())
        for equality in equalities(where.this):
            left, right = equality.left, equality.right
            if isinstance(right, exp.Column) and isinstance(left, exp.Literal):
                left, right = right, left
            if not isinstance(left, exp.Column) or not isinstance(right, exp.Literal):
                continue
            candidates = []
            for dataset in datasets:
                if dataset["name"].lower() not in scope_names:
                    continue
                if left.table and aliases.get(left.table.lower()) != dataset["name"].lower():
                    continue
                op = operations_by_id[dataset["operation_id"]]
                for param in op["parameters"]:
                    sql_name = f"param_{param['name']}" if param.get("type") == "array" else param["name"]
                    if param["in"] in {"path", "query"} and sql_name.lower() == left.name.lower():
                        candidates.append((dataset, param))
            if len(candidates) != 1:
                continue
            dataset, param = candidates[0]
            value = right.this if right.is_string else int(right.this) if right.this.isdigit() else float(right.this)
            if value == "" and param["required"]:
                raise ValueError(f"Preencha no WHERE o parâmetro obrigatório: {param['name']}")
            target = bound.setdefault(dataset["name"], {}).setdefault(param["in"], {})
            existing = target.get(param["name"])
            if existing is not None and str(existing) != str(value):
                raise ValueError(f"Valores conflitantes para o parâmetro: {param['name']}")
            target[param["name"]] = value
    return bound


def at_path(payload: object, path: str | None) -> object:
    if not path or path == ".":
        return payload
    current = payload
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            raise ValueError(f"Caminho de resposta ausente: {path}")
        current = current[key]
    return current


def _safe_http_get(url: str, **kwargs):
    return pinned_https_get(url, **kwargs)


def extract(source: dict, dataset: dict, parameters: dict, cancelled: Event, deadline: float, progress=None,
            budget: dict | None = None, row_limit: int | None = None, page_sink=None,
            resume: dict | None = None, max_pages: int = MAX_PAGES,
            stop_after_page: bool = False) -> tuple[pd.DataFrame, dict]:
    op = next(o for o in source["operations"] if o["operation_id"] == dataset["operation_id"])
    path = op["path"]
    declared = {(p["name"], p["in"]): p for p in op["parameters"]}
    supplied = parameters.get(dataset["name"], {})
    path_values = supplied.get("path", {})
    query_values = supplied.get("query", {})
    paging = dataset["pagination"]
    automatic_paging = ({paging["page_param"], paging["size_param"]} if paging["mode"] == "page"
                        else {paging["size_param"]} if paging["mode"] == "cursor" else set())
    for p in op["parameters"]:
        if p["required"] and p["in"] == "path" and p["name"] not in path_values:
            raise ValueError(f"Parâmetro de rota obrigatório: {p['name']}")
        if p["required"] and p["in"] == "query" and p["name"] not in query_values and p["name"] not in automatic_paging:
            raise ValueError(f"Parâmetro de query obrigatório: {p['name']}")
        if p["required"] and p["in"] == "header" and not (source["auth"].get("kind") == "api_key" and source["auth"].get("header_name", "X-API-Key").lower() == p["name"].lower()):
            raise ValueError(f"Header obrigatório sem configuração de backend: {p['name']}")
    if any((k, "path") not in declared for k in path_values) or any((k, "query") not in declared for k in query_values):
        raise ValueError("Parâmetro não documentado")
    for key, value in path_values.items():
        if not isinstance(value, (str, int, float)) or not re.fullmatch(r"[A-Za-z0-9_.~#-]+", str(value)):
            raise ValueError(f"Valor de rota inválido: {key}")
        path = path.replace("{" + key + "}", quote(str(value), safe=""))
    if "{" in path:
        raise ValueError("Rota possui parâmetros não preenchidos")
    auth = source["auth"]
    validate_auth_envs(auth)
    adapter_auth = {"kind": "none"} if auth.get("kind") in {"oauth2_client_credentials", "oauth2_generic"} else auth
    adapter = APISourceAdapter(endpoint=path, base_url=source["base_url"], auth=adapter_auth,
                               api_key_value=api_key_value(auth),
                               requests_per_minute=int(source.get("requests_per_minute", 60)),
                               _http_get=_safe_http_get)
    if auth.get("kind") == "oauth2_client_credentials":
        values = {}
        for field in ("client_id_env", "client_secret_env", "token_url_env"):
            env_name = auth[field]
            values[field] = os.getenv(env_name)
            if not values[field]:
                raise ValueError(f"Variável OAuth2 não definida no backend: {env_name}")
        token_url = values["token_url_env"]
        public_address(token_url)
        adapter._auth_client = ClientCredentialsClient(
            token_url=token_url, client_id=values["client_id_env"],
            client_secret=values["client_secret_env"],
            scope=os.environ.get(auth.get("scope_env", ""), ""), http_post=pinned_https_post,
        )
    elif auth.get("kind") == "oauth2_generic":
        adapter._auth_client = tenant_oauth_client(source["tenant_id"], source["base_url"])
    adapter._timeout = 10
    adapter._max_retries = min(adapter._max_retries, 3)
    rows = []
    pages = int((resume or {}).get("pages", 0))
    record_count = int((resume or {}).get("records", 0))
    total = (resume or {}).get("reported_total")
    limited = False
    effective_size = min(paging["size"], row_limit) if row_limit and paging["mode"] in {"page", "cursor"} else paging["size"]
    cursor = (resume or {}).get("cursor", query_values.get(paging["cursor_param"])) if paging["mode"] == "cursor" else None
    seen_cursors = set((resume or {}).get("seen_cursors", []))
    if cursor:
        seen_cursors.add(cursor)
    while True:
        if cancelled.is_set() or time.monotonic() > deadline:
            raise ValueError("Extração cancelada ou tempo limite excedido; nenhum resultado parcial foi retornado")
        if pages >= max_pages:
            raise ValueError("Orçamento de páginas atingido; nenhum resultado parcial foi retornado")
        if budget is not None:
            if budget["remaining"] <= 0:
                raise ValueError("Orçamento total de requisições atingido; nenhum resultado parcial foi retornado")
            budget["remaining"] -= 1
        params = dict(query_values)
        if paging["mode"] == "page":
            params[paging["page_param"]] = paging["start_page"] + pages
            params[paging["size_param"]] = effective_size
        elif paging["mode"] == "cursor":
            params[paging["size_param"]] = effective_size
            if cursor:
                params[paging["cursor_param"]] = cursor
        response = adapter._make_request(adapter.full_endpoint_url, params, adapter._main_rate_limiter)
        payload = response.json()
        page_data = at_path(payload, dataset.get("data_path"))
        if not dataset.get("data_path") and isinstance(page_data, dict) and isinstance(page_data.get("items"), list) and (op.get("response_schema") or {}).get("type") == "array":
            page_data = page_data["items"]
        if isinstance(page_data, dict):
            page_data = [page_data]
        if not isinstance(page_data, list) or any(not isinstance(item, dict) for item in page_data):
            raise ValueError("Resposta não é lista de objetos nem objeto JSON")
        pages += 1
        if row_limit and page_sink:
            page_data = page_data[:max(0, row_limit - record_count)]
        if not page_sink:
            rows.extend(page_data)
        record_count += len(page_data)
        if row_limit and (record_count if page_sink else len(rows)) >= row_limit:
            rows = rows[:row_limit]
            limited = True
        if not page_sink and len(rows) > MAX_RECORDS:
            raise ValueError("Orçamento de registros atingido; nenhum resultado parcial foi retornado")
        complete = limited or paging["mode"] == "none"
        if not complete and paging["mode"] == "cursor":
            next_cursor = payload
            for part in paging["cursor_path"].split("."):
                next_cursor = next_cursor.get(part) if isinstance(next_cursor, dict) else None
            if not next_cursor:
                complete = True
            elif not isinstance(next_cursor, str) or next_cursor in seen_cursors:
                raise ValueError("Cursor de paginação inválido ou repetido; nenhum resultado parcial foi retornado")
            else:
                seen_cursors.add(next_cursor)
                cursor = next_cursor
        elif not complete and paging["mode"] == "page" and paging.get("total_path"):
            total = int(at_path(payload, paging["total_path"]))
            complete = record_count >= total
        elif not complete and paging["mode"] == "page" and paging.get("has_more_path"):
            if not at_path(payload, paging["has_more_path"]):
                complete = True
        elif not complete and paging["mode"] == "page" and len(page_data) < paging["size"]:
            complete = True
        if page_sink:
            page_sink(page_data, {"pages": pages, "records": record_count, "cursor": cursor,
                                  "seen_cursors": sorted(seen_cursors), "reported_total": total,
                                  "complete": complete})
        if progress:
            progress({"dataset": dataset["name"], "pages": pages, "records": record_count if page_sink else len(rows)})
        if complete or stop_after_page:
            break
    if page_sink:
        return pd.DataFrame(), {"dataset": dataset["name"], "operation_id": op["operation_id"], "pages": pages,
                                "records": record_count, "complete": complete, "reported_total": total, "limited_by_sql": limited}
    frame = pd.json_normalize(rows, sep="_")
    if int(frame.memory_usage(deep=True).sum()) > 100_000_000:
        raise ValueError("Dataset excede o orçamento de memória; nenhum resultado parcial foi retornado")
    if frame.empty and len(frame.columns) == 0:
        schema = op.get("response_schema") or {}
        props = schema.get("items", schema).get("properties", {})
        frame = pd.DataFrame(columns=list(props) or ["_empty"])
    for name, value in {**path_values, **query_values}.items():
        parameter = next((item for item in op["parameters"] if item["name"] == name and item["in"] in {"path", "query"}), None)
        column_name = f"param_{name}" if parameter and parameter.get("type") == "array" else name
        if column_name not in frame.columns:
            frame[column_name] = value
    return frame, {"dataset": dataset["name"], "operation_id": op["operation_id"], "pages": pages, "records": len(rows), "complete": True, "reported_total": total, "limited_by_sql": limited}


class LiveService:
    def __init__(self, catalog: Catalog | None = None):
        self.catalog = catalog or Catalog()
        workers = max(1, min(4, int(os.getenv("LIVE_API_EXECUTION_WORKERS", "4"))))
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.executions: dict[str, dict] = {}
        self.sessions: dict[tuple[str, str], dict] = {}
        self.snapshot_locks: dict[str, Lock] = {}
        self.source_locks: dict[tuple[str, str], Lock] = {}
        self.lock = Lock()

    def preview(self, user: str, source_id: str, sql: str, reuse: bool = False, parameters: dict | None = None) -> dict:
        source = self.catalog.get(user, source_id)
        if not source:
            raise ValueError("Fonte não encontrada")
        datasets = plan(sql, source)
        bound = bind_sql_parameters(sql, source, datasets, parameters or {})
        operations = {op["operation_id"]: op for op in source["operations"]}
        referenced = {table.name.lower() for table in parse(sql, read="duckdb")[0].find_all(exp.Table)}
        children = child_tables(source)
        requested_children = [child for child in children if child["name"].lower() in referenced]
        simple_limit = safe_row_limit(sql, datasets, requested_children)
        endpoint_plans = []
        for dataset in datasets:
            op = operations[dataset["operation_id"]]
            paging = dataset["pagination"]["mode"]
            supplied = bound.get(dataset["name"], {})
            snapshot = Snapshot(self.catalog.root, user, source, dataset, supplied, self.catalog.drive_store)
            cached = bool(reuse and (snapshot.database_path() or snapshot.state.get("collection_complete")))
            endpoint_plans.append({
                "dataset": dataset["name"], "path": op["path"], "pagination": paging,
                "max_pages": 0 if cached else 1 if paging == "none" else MAX_PAGES if simple_limit else MAX_SNAPSHOT_PAGES,
                "cached": cached, "saved_pages": snapshot.state["pages"] if not cached else 0,
                "http_parameters": sorted([*supplied.get("path", {}), *supplied.get("query", {})]),
                "missing_required": [p["name"] for p in op["parameters"] if p["required"] and p["in"] in {"path", "query"}
                                     and p["name"] not in supplied.get(p["in"], {})
                                     and not (paging == "page" and p["name"] in {dataset["pagination"]["page_param"], dataset["pagination"]["size_param"]})
                                     and not (paging == "cursor" and p["name"] == dataset["pagination"]["size_param"])],
            })
        max_pages = sum(item["max_pages"] for item in endpoint_plans)
        return {"endpoints": endpoint_plans, "child_tables": [child["name"] for child in requested_children],
                "max_pages": max_pages, "max_http_attempts": max_pages * 3,
                "reuse_requested": reuse, "limit_pushdown": simple_limit if not any(item["cached"] for item in endpoint_plans) else None}

    def collect_page(self, user: str, source_id: str, sql: str, dataset_name: str,
                     parameters: dict | None = None, checkpoint: dict | None = None,
                     reuse: bool = False) -> dict:
        """Fetch one documented API page for browser-side SQL without sending credentials."""
        source = self.catalog.get(user, source_id)
        if not source:
            raise ValueError("Fonte não encontrada")
        datasets = plan(sql, source)
        dataset = next((item for item in datasets if item["name"] == dataset_name), None)
        if not dataset:
            raise ValueError("Dataset não usado pela consulta")
        bound = bind_sql_parameters(sql, source, datasets, parameters or {})
        resume = checkpoint or {}
        if not isinstance(resume, dict) or len(json.dumps(resume).encode()) > 16_000:
            raise ValueError("Checkpoint de paginação inválido")
        pages = resume.get("pages", 0)
        records = resume.get("records", 0)
        cursor = resume.get("cursor")
        seen = resume.get("seen_cursors", [])
        if (not isinstance(pages, int) or isinstance(pages, bool) or pages < 0 or pages >= MAX_SNAPSHOT_PAGES
                or not isinstance(records, int) or isinstance(records, bool) or records < 0
                or (cursor is not None and (not isinstance(cursor, str) or len(cursor) > 1024))
                or not isinstance(seen, list) or any(not isinstance(value, str) or len(value) > 1024 for value in seen)):
            raise ValueError("Checkpoint de paginação inválido")
        referenced = {table.name.lower() for table in parse(sql, read="duckdb")[0].find_all(exp.Table)}
        children = [child for child in child_tables(source) if child["parent_dataset"] == dataset_name
                    and child["name"].lower() in referenced]
        simple_limit = safe_row_limit(sql, datasets, children)
        all_children = [child for child in child_tables(source) if child["parent_dataset"] == dataset_name]
        snapshot = Snapshot(self.catalog.root, user, source, dataset, bound.get(dataset_name, {}), self.catalog.drive_store)
        with self.lock:
            snapshot_lock = self.snapshot_locks.setdefault(str(snapshot.folder), Lock())
        with snapshot_lock:
            snapshot.state = snapshot._read_manifest()
            if checkpoint is None:
                snapshot.prepare(refresh=not reuse or (not snapshot.state.get("collection_complete") and snapshot.state["pages"] == 0))
            saved = snapshot.state
            # Deliver saved pages first so a new browser session can use a complete
            # collection from Drive without calling the external API again.
            if reuse and pages < saved["pages"]:
                next_page = pages + 1
                page_rows = snapshot.read_page("data", next_page)
                cumulative = saved.get("page_records", {}).get(str(next_page))
                if cumulative is None:
                    cumulative = sum(len(snapshot.read_page("data", number)) for number in range(1, next_page + 1))
                previous = saved.get("page_records", {}).get(str(pages), 0)
                if cumulative > previous and len(page_rows) != cumulative - previous:
                    raise ValueError("Página salva no Google Drive está incompleta; atualize os dados")
                complete = bool(saved.get("collection_complete") and next_page == saved["pages"])
                next_state = ({"pages": next_page, "records": cumulative, "replay": True}
                              if next_page < saved["pages"] else
                              {key: saved.get(key) for key in ("pages", "records", "cursor", "seen_cursors", "reported_total", "complete")})
                next_state["complete"] = complete
                child_rows = {child["name"]: snapshot.read_page(child["name"], next_page) for child in children}
                columns = list(page_rows[0]) if page_rows else sorted(declared_columns(source, dataset)[0]) or ["_empty"]
                return {"dataset": dataset_name, "rows": page_rows, "columns": columns,
                        "children": child_rows, "child_columns": {child["name"]: list(child_rows[child["name"]][0]) if child_rows[child["name"]] else [column["name"] for column in child["columns"]] for child in children},
                        "checkpoint": next_state, "complete": complete, "pages": next_page, "records": cumulative}
            if checkpoint is not None and (pages != saved["pages"] or records != saved["records"]
                    or (not resume.get("replay") and cursor != saved.get("cursor"))):
                raise ValueError("Checkpoint da coleta desatualizado; reinicie a consulta")
            if saved.get("collection_complete"):
                raise ValueError("Coleta já concluída; ative Reutilizar dados salvos")
            captured: dict = {}

            def page_sink(rows: list[dict], state: dict) -> None:
                snapshot.append_page(rows, state, source, dataset, bound, all_children)
                captured["checkpoint"] = state

            _, stats = extract(source, dataset, bound, Event(), time.monotonic() + MAX_SECONDS,
                               row_limit=simple_limit, page_sink=page_sink, resume=saved,
                               max_pages=saved["pages"] + 1, stop_after_page=True)
            next_page = stats["pages"]
            page_rows = snapshot.read_page("data", next_page)
            if len(page_rows) != stats["records"] - saved["records"]:
                raise ValueError("Página coletada não foi persistida completamente")
            child_rows = {child["name"]: snapshot.read_page(child["name"], next_page) for child in children}
            columns = list(page_rows[0]) if page_rows else sorted(declared_columns(source, dataset)[0]) or ["_empty"]
            return {"dataset": dataset_name, "rows": page_rows, "columns": columns,
                    "children": child_rows, "child_columns": {child["name"]: list(child_rows[child["name"]][0]) if child_rows[child["name"]] else [column["name"] for column in child["columns"]] for child in children},
                    "checkpoint": captured["checkpoint"], "complete": stats["complete"],
                    "pages": stats["pages"], "records": stats["records"]}

    def start(self, user: str, source_id: str, sql: str, reuse: bool = False, parameters: dict | None = None) -> str:
        source = self.catalog.get(user, source_id)
        if not source:
            raise ValueError("Fonte não encontrada")
        datasets = plan(sql, source)
        parameters = bind_sql_parameters(sql, source, datasets, parameters or {})
        preview = self.preview(user, source_id, sql, reuse, parameters)
        execution_id = uuid4().hex
        item = {"id": execution_id, "user": user, "source_id": source_id, "status": "queued", "cancel": Event(), "result": None, "error": None, "started_at": time.time(), "plan": preview, "progress": None}
        with self.lock:
            self.executions = {key: value for key, value in self.executions.items()
                               if value["status"] in {"queued", "running"}
                               or time.time() - value.get("finished_at", value["started_at"]) < SESSION_TTL}
            if sum(1 for value in self.executions.values() if value["status"] in {"queued", "running"}) >= 20 or sum(1 for value in self.executions.values() if value["user"] == user and value["status"] in {"queued", "running"}) >= 2:
                raise ValueError("Limite de execuções simultâneas atingido")
            self.executions[execution_id] = item
        self.pool.submit(self._run, item, source, datasets, sql, reuse, parameters)
        return execution_id

    def _run(self, item: dict, source: dict, datasets: list[dict], sql: str, reuse: bool, parameters: dict):
        if item["plan"]["limit_pushdown"] is None:
            self._run_snapshots(item, source, datasets, sql, reuse, parameters)
            return
        deadline = time.monotonic() + MAX_SECONDS
        key = (item["user"], item["source_id"])
        item["status"] = "running"
        started = time.monotonic()
        collection = []
        frames = {}
        fingerprints = {}
        budget = {"remaining": MAX_TOTAL_PAGES}
        try:
            referenced = {table.name.lower() for table in parse(sql, read="duckdb")[0].find_all(exp.Table)}
            selected_children = [child for child in child_tables(source) if child["name"].lower() in referenced]
            with self.lock:
                if not reuse:
                    self.sessions.pop(key, None)
                session = self.sessions.get(key)
                if session and time.time() - session["updated"] > SESSION_TTL:
                    self.sessions.pop(key, None)
                    session = None
                if reuse and session:
                    frames = dict(session["frames"])
                    fingerprints = dict(session["fingerprints"])
            for dataset in datasets:
                name = dataset["name"]
                fingerprint = json.dumps(parameters.get(name, {}), sort_keys=True)
                if reuse and name in frames and fingerprints.get(name) == fingerprint:
                    collection.append({"dataset": name, "pages": 0, "records": len(frames[name]), "complete": True, "reused": True})
                    continue
                row_limit = item["plan"]["limit_pushdown"] if len(datasets) == 1 else None
                frame, stats = extract(source, dataset, parameters, item["cancel"], deadline, lambda value: item.update(progress=value), budget, row_limit=row_limit)
                frames[name] = frame
                fingerprints[name] = fingerprint
                collection.append(stats)
                if sum(int(f.memory_usage(deep=True).sum()) for f in frames.values()) > 100_000_000:
                    raise ValueError("Execução excede o orçamento total de memória; nenhum resultado parcial foi retornado")
            api_ms = round((time.monotonic() - started) * 1000)
            child_frames = {child["name"]: child_frame(frames[child["parent_dataset"]], child)
                            for child in selected_children}
            if sum(int(f.memory_usage(deep=True).sum()) for f in [*frames.values(), *child_frames.values()]) > 100_000_000:
                raise ValueError("Execução excede o orçamento total de memória; nenhum resultado parcial foi retornado")
            dataset_columns = {
                dataset["name"]: [{"name": str(name), "type": str(dtype)} for name, dtype in zip(frames[dataset["name"]].columns, frames[dataset["name"]].dtypes)]
                for dataset in datasets
            }
            dataset_columns.update({name: [{"name": str(column), "type": str(dtype)} for column, dtype in zip(frame.columns, frame.dtypes)]
                                    for name, frame in child_frames.items()})
            schema_warnings = []
            for dataset in datasets:
                expected, dynamic = declared_columns(source, dataset)
                if dynamic:
                    continue
                unexpected = sorted(set(map(str, frames[dataset["name"]].columns)) - expected - {"_empty"})
                if unexpected:
                    preview_names = ", ".join(unexpected[:8])
                    schema_warnings.append(f"{dataset['name']}: campos não descritos no OpenAPI: {preview_names}")
            if item["cancel"].is_set():
                raise ValueError("Execução cancelada")
            con = duckdb.connect(":memory:", config={"enable_external_access": "false", "memory_limit": "256MB", "threads": "2"})
            try:
                item["connection"] = con
                for dataset in datasets:
                    con.register(dataset["name"], frames[dataset["name"]])
                for name, frame in child_frames.items():
                    con.register(name, frame)
                timer = Timer(max(0.01, deadline - time.monotonic()), con.interrupt)
                timer.start()
                try:
                    cursor = con.execute(sql)
                    columns = [d[0] for d in cursor.description]
                    tuples = cursor.fetchmany(MAX_RESULTS + 1)
                finally:
                    timer.cancel()
                if len(tuples) > MAX_RESULTS:
                    raise ValueError("Resultado excede o orçamento de linhas; nenhum resultado parcial foi retornado")
                sql_ms = round((time.monotonic() - started) * 1000) - api_ms
                result_df = pd.DataFrame(tuples, columns=columns)
                rows = json.loads(result_df.to_json(orient="records", date_format="iso", default_handler=str))
                item["result"] = {"columns": columns, "rows": rows, "row_count": len(rows), "type": "select", "api_ms": api_ms, "sql_ms": sql_ms, "collection": collection, "dataset_columns": dataset_columns, "schema_warnings": schema_warnings, "complete": True}
                item["status"] = "completed"
                if reuse and not any(part.get("limited_by_sql") for part in collection) and sum(int(f.memory_usage(deep=True).sum()) for f in frames.values()) < 100_000_000:
                    with self.lock:
                        self.sessions[key] = {"frames": frames, "fingerprints": fingerprints, "updated": time.time()}
            finally:
                item.pop("connection", None)
                con.close()
        except Exception as exc:
            item["status"] = "cancelled" if item["cancel"].is_set() else "failed"
            item["error"] = execution_error(exc)
        item["finished_at"] = time.time()

    def _run_snapshots(self, item: dict, source: dict, datasets: list[dict], sql: str,
                       reuse: bool, parameters: dict) -> None:
        key = (item["user"], item["source_id"])
        with self.lock:
            source_lock = self.source_locks.setdefault(key, Lock())
        with source_lock:
            self._run_snapshots_locked(item, source, datasets, sql, reuse, parameters)

    def _run_snapshots_locked(self, item: dict, source: dict, datasets: list[dict], sql: str,
                              reuse: bool, parameters: dict) -> None:
        item["status"] = "running"
        started = time.monotonic()
        deadline = started + MAX_SNAPSHOT_SECONDS
        collection = []
        snapshots = {}
        con = None
        try:
            prune_source_snapshots(self.catalog.root, item["user"], item["source_id"])
            referenced = {table.name.lower() for table in parse(sql, read="duckdb")[0].find_all(exp.Table)}
            all_children = child_tables(source)
            for dataset in datasets:
                name = dataset["name"]
                children = [child for child in all_children if child["parent_dataset"] == name]
                snapshot = Snapshot(self.catalog.root, item["user"], source, dataset, parameters.get(name, {}), self.catalog.drive_store)
                with self.lock:
                    snapshot_lock = self.snapshot_locks.setdefault(str(snapshot.folder), Lock())
                with snapshot_lock:
                    snapshot.state = snapshot._read_manifest()
                    database = snapshot.database_path() if reuse else None
                    if database:
                        collection.append({"dataset": name, "pages": 0, "records": snapshot.state["records"],
                                           "complete": True, "reused": True, "snapshot": True})
                    else:
                        snapshot.prepare(refresh=not reuse)
                        resumed_pages = snapshot.state["pages"]
                        if snapshot.state.get("collection_complete"):
                            stats = {"dataset": name, "pages": resumed_pages, "records": snapshot.state["records"],
                                     "complete": True, "resumed": True}
                        else:
                            _, stats = extract(
                                source, dataset, parameters, item["cancel"], deadline,
                                lambda value: item.update(progress={**value, "phase": "collecting", "resumed": bool(resumed_pages)}), page_sink=lambda rows, checkpoint:
                                    snapshot.append_page(rows, checkpoint, source, dataset, parameters, children),
                                resume=snapshot.state, max_pages=MAX_SNAPSHOT_PAGES,
                            )
                        item["progress"] = {"dataset": name, "pages": stats["pages"], "records": stats["records"], "phase": "preparing_sql"}
                        database = snapshot.materialize(source, dataset, children, item["cancel"],
                                                        lambda connection: item.update(connection=connection))
                        collection.append({**stats, "snapshot": True, "resumed": bool(resumed_pages)})
                snapshots[name] = (database, children)
            api_ms = round((time.monotonic() - started) * 1000)
            if item["cancel"].is_set():
                raise ValueError("Execução cancelada")
            con = duckdb.connect(":memory:", config={"memory_limit": "256MB", "threads": "2"})
            item["connection"] = con
            dataset_columns = {}
            schema_warnings = []
            for index, dataset in enumerate(datasets):
                name = dataset["name"]
                database, children = snapshots[name]
                alias = f"snapshot_{index}"
                safe_path = str(database).replace("\\", "/").replace("'", "''")
                con.execute(f"ATTACH '{safe_path}' AS {quote_ident(alias)} (READ_ONLY)")
                con.execute(f"CREATE TEMP VIEW {quote_ident(name)} AS SELECT * FROM {quote_ident(alias)}.data")
                dataset_columns[name] = [{"name": row[0], "type": row[1]} for row in con.execute(f"DESCRIBE {quote_ident(name)}").fetchall()]
                expected, dynamic = declared_columns(source, dataset)
                if not dynamic:
                    unexpected = sorted({column["name"] for column in dataset_columns[name]} - expected - {"_empty"})
                    if unexpected:
                        schema_warnings.append(f"{name}: campos não descritos no OpenAPI: {', '.join(unexpected[:8])}")
                for child in children:
                    if child["name"].lower() not in referenced:
                        continue
                    con.execute(f"CREATE TEMP VIEW {quote_ident(child['name'])} AS SELECT * FROM {quote_ident(alias)}.{quote_ident(child['name'])}")
                    dataset_columns[child["name"]] = [{"name": row[0], "type": row[1]} for row in con.execute(f"DESCRIBE {quote_ident(child['name'])}").fetchall()]
            con.execute("SET enable_external_access=false")
            timer = Timer(max(0.01, min(MAX_SECONDS, deadline - time.monotonic())), con.interrupt)
            timer.start()
            try:
                cursor = con.execute(sql)
                columns = [column[0] for column in cursor.description]
                tuples = cursor.fetchmany(MAX_RESULTS + 1)
            finally:
                timer.cancel()
            if len(tuples) > MAX_RESULTS:
                raise ValueError("Resultado excede 10 mil linhas. A coleta completa foi salva; use LIMIT para exibir uma amostra ou uma agregação para resumir os dados.")
            result_df = pd.DataFrame(tuples, columns=columns)
            rows = json.loads(result_df.to_json(orient="records", date_format="iso", default_handler=str))
            item["result"] = {"columns": columns, "rows": rows, "row_count": len(rows), "type": "select",
                              "api_ms": api_ms, "sql_ms": round((time.monotonic() - started) * 1000) - api_ms,
                              "collection": collection, "dataset_columns": dataset_columns,
                              "schema_warnings": schema_warnings, "complete": True}
            item["status"] = "completed"
        except Exception as exc:
            item["status"] = "cancelled" if item["cancel"].is_set() else "failed"
            item["error"] = execution_error(exc)
        finally:
            item["finished_at"] = time.time()
            item.pop("connection", None)
            if con:
                con.close()

    def get(self, user: str, execution_id: str) -> dict | None:
        with self.lock:
            item = self.executions.get(execution_id)
            if not item or item["user"] != user:
                return None
            return {k: item[k] for k in ("id", "status", "result", "error", "started_at", "plan", "progress")}

    def cancel(self, user: str, execution_id: str) -> bool:
        with self.lock:
            item = self.executions.get(execution_id)
            if not item or item["user"] != user:
                return False
            item["cancel"].set()
            con = item.get("connection")
            if con:
                con.interrupt()
            return True

    def close_session(self, user: str, source_id: str) -> None:
        with self.lock:
            self.sessions.pop((user, source_id), None)
            source_lock = self.source_locks.setdefault((user, source_id), Lock())
            for item in self.executions.values():
                if item["user"] == user and item["source_id"] == source_id and item["status"] in {"queued", "running"}:
                    item["cancel"].set()
                    if item.get("connection"):
                        item["connection"].interrupt()
        with source_lock:
            clear_source_snapshots(self.catalog.root, user, source_id, self.catalog.drive_store)
