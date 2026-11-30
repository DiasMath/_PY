from __future__ import annotations

import hashlib
import base64
import json
import os
from pathlib import Path
import re
from threading import RLock
from urllib.parse import urlparse
from uuid import uuid4

import jsonref
import yaml
from pydantic import BaseModel, Field, model_validator
from cryptography.fernet import Fernet
from core.live_api.children import _combined_schema, child_tables
from core.live_api.drive_store import DriveStore, configured_store
from core.live_api.http import get as pinned_https_get, public_address


IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")


def public_https_url(url: str) -> str:
    public_address(url)
    return url


def validate_auth_envs(auth: dict) -> None:
    allowed = {item.strip() for item in os.getenv("LIVE_API_ALLOWED_SECRET_ENVS", "").split(",") if item.strip()}
    for field, value in auth.items():
        if field.endswith("_env"):
            if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
                raise ValueError(f"Referência de variável inválida: {field}")
            if value not in allowed:
                raise ValueError(f"Variável {value} não autorizada para conexões Live API")


def _reject_external_refs(value: object) -> None:
    """Bound reference expansion before jsonref materializes the document."""
    root = value
    budget = [200_000]

    def walk(node: object, depth: int, ancestors: frozenset[int], refs: frozenset[str]) -> None:
        budget[0] -= 1
        if budget[0] < 0 or depth > 64:
            raise ValueError("Especificação possui referências ou profundidade excessivas")
        if not isinstance(node, (dict, list)):
            return
        if id(node) in ancestors:
            raise ValueError("Especificação possui estrutura recursiva")
        ancestors = ancestors | {id(node)}
        if isinstance(node, dict):
            ref = node.get("$ref")
            if ref is not None:
                if not isinstance(ref, str) or not ref.startswith("#/"):
                    raise ValueError("Apenas referências internas da especificação são permitidas")
                if ref in refs:
                    raise ValueError("Referência recursiva não é suportada")
                target = root
                try:
                    for part in ref[2:].split("/"):
                        part = part.replace("~1", "/").replace("~0", "~")
                        target = target[int(part)] if isinstance(target, list) else target[part]
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise ValueError("Referência interna não encontrada") from exc
                walk(target, depth + 1, ancestors, refs | {ref})
            for child in node.values():
                walk(child, depth + 1, ancestors, refs)
        else:
            for child in node:
                walk(child, depth + 1, ancestors, refs)

    walk(value, 0, frozenset(), frozenset())


def parse_spec(text: str) -> dict:
    if len(text.encode("utf-8")) > 2_000_000:
        raise ValueError("Especificação excede 2 MB")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("JSON/YAML inválido") from exc
    if not isinstance(data, dict) or not (str(data.get("openapi", "")).startswith(("3.0.", "3.1.")) or str(data.get("swagger", "")) == "2.0"):
        raise ValueError("Use OpenAPI 3.0/3.1 ou Swagger 2.0")
    _reject_external_refs(data)
    return data


def fetch_spec(url: str) -> dict:
    response = pinned_https_get(url, timeout=10, max_bytes=2_000_000)
    if not response.ok:
        raise ValueError(f"A URL da documentação retornou HTTP {response.status_code}. Informe o arquivo OpenAPI JSON/YAML, não apenas a URL base da API")
    parsed = urlparse(url)
    if parsed.hostname == "developer.bling.com.br" and parsed.path.rstrip("/") == "/referencia":
        html = response.content.decode("utf-8")
        script = re.search(r"/build/assets/reference-[A-Za-z0-9_-]+\.js", html)
        if not script:
            raise ValueError("Não foi possível localizar o OpenAPI na referência do Bling")
        origin = "https://developer.bling.com.br"
        script_response = pinned_https_get(origin + script.group(), timeout=10, max_bytes=500_000)
        if not script_response.ok:
            raise ValueError("Não foi possível carregar a referência OpenAPI do Bling")
        spec_path = re.search(r"/build/assets/openapi-[A-Za-z0-9_-]+\.json",
                              script_response.content.decode("utf-8"))
        if not spec_path:
            raise ValueError("Não foi possível localizar o arquivo OpenAPI do Bling")
        response = pinned_https_get(origin + spec_path.group(), timeout=10, max_bytes=2_000_000)
        if not response.ok:
            raise ValueError("Não foi possível carregar o arquivo OpenAPI do Bling")
    return parse_spec(response.content.decode("utf-8"))


class Pagination(BaseModel):
    mode: str = "none"
    page_param: str = "page"
    size_param: str = "limit"
    cursor_param: str = "after"
    cursor_path: str = "paging.cursors.after"
    size: int = Field(default=100, ge=1, le=1000)
    start_page: int = 1
    total_path: str | None = None
    has_more_path: str | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.mode not in {"none", "page", "cursor"}:
            raise ValueError("Paginação suportada: none, page ou cursor")
        return self


class Dataset(BaseModel):
    name: str
    operation_id: str
    data_path: str | None = None
    pagination: Pagination

    @model_validator(mode="after")
    def valid(self):
        if not IDENTIFIER.fullmatch(self.name):
            raise ValueError("Nome de dataset deve ser identificador SQL simples")
        return self


class SourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    tenant_id: str = Field(default="default", pattern=r"^[A-Za-z_0-9-]{1,64}$")
    base_url: str
    spec: dict
    spec_url: str | None = None
    auth: dict = Field(default_factory=lambda: {"kind": "none"})
    datasets: list[Dataset]


class SourceUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    tenant_id: str = Field(pattern=r"^[A-Za-z_0-9-]{1,64}$")
    base_url: str
    auth: dict
    datasets: list[Dataset]


def _cipher() -> Fernet:
    secret = os.getenv("LIVE_API_INTERNAL_KEY", "")
    if len(secret) < 32:
        raise ValueError("Configure LIVE_API_INTERNAL_KEY com pelo menos 32 caracteres para salvar API Keys")
    key = hashlib.sha256(b"datamat-live-api-credentials-v1:" + secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def api_key_value(auth: dict) -> str | None:
    token = auth.get("key_ciphertext")
    return _cipher().decrypt(token.encode()).decode() if token else None


def public_source(source: dict) -> dict:
    auth = source.get("auth", {"kind": "none"})
    result = {key: source[key] for key in ("id", "name", "tenant_id", "base_url", "datasets")}
    result["operations"] = operations(source["spec"])
    result["child_tables"] = child_tables(source | {"operations": result["operations"]})
    result["spec_url"] = source.get("spec_url")
    return result | {
        "auth": {key: auth[key] for key in ("kind", "key_env", "header_name", "key_prefix", "username_env", "password_env", "client_id_env", "client_secret_env", "token_url_env", "scope_env") if key in auth} | {"has_key": bool(auth.get("key_ciphertext"))}
    }


def operations(spec: dict) -> list[dict]:
    _reject_external_refs(spec)
    resolved = jsonref.replace_refs(spec, proxies=False, lazy_load=False)
    result = []
    for path, item in resolved.get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        common = item.get("parameters", [])
        for method, op in item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options"} or not isinstance(op, dict):
                continue
            params = [*common, *op.get("parameters", [])]
            responses = op.get("responses", {})
            success = next((v for k, v in responses.items() if str(k).startswith("2")), {})
            schema = success.get("content", {}).get("application/json", {}).get("schema", {}) if "openapi" in spec else success.get("schema", {})
            parameter_details = []
            for p in params:
                if not isinstance(p, dict):
                    continue
                parameter_schema = p.get("schema") or {}
                if not isinstance(parameter_schema, dict):
                    parameter_schema = {}
                parameter_details.append({
                    "name": p.get("name"), "in": p.get("in"), "required": p.get("required", False),
                    "type": p.get("type") or parameter_schema.get("type"),
                    "items_type": (parameter_schema.get("items") or {}).get("type") if isinstance(parameter_schema.get("items"), dict) else None,
                    "description": str(p.get("description") or "")[:500],
                    "enum": (parameter_schema.get("enum") or p.get("enum") or [])[:50],
                    "example": p.get("example", parameter_schema.get("example")),
                    "default": parameter_schema.get("default", p.get("default")),
                    "style": p.get("style"), "explode": p.get("explode"),
                })
            result.append({
                "operation_id": op.get("operationId") or f"{method.lower()}_{hashlib.sha256(path.encode()).hexdigest()[:12]}",
                "method": method.upper(), "path": path,
                "summary": op.get("summary") or op.get("description") or "",
                "tags": op.get("tags") or [path.strip("/").split("/")[0] or "root"],
                "parameters": parameter_details,
                "security": op.get("security", resolved.get("security", [])),
                "response_schema": schema,
            })
    return result


def _record_arrays(schema: dict) -> list[str]:
    properties = _combined_schema(schema).get("properties") or {}
    return [key for key, value in properties.items()
            if key.lower() in {"items", "data", "results", "records", "content"}
            and isinstance(value, dict) and value.get("type") == "array"
            and isinstance(value.get("items"), dict)
            and _combined_schema(value["items"]).get("type") == "object"]


def _upgrade_wrapped_datasets(ops: list[dict], datasets: list[dict]) -> list[str]:
    """Complete old mappings that left a documented object-list wrapper at the root.

    A non-null data_path (including '.') is an explicit choice and is preserved.
    """
    by_id = {op["operation_id"]: op for op in ops}
    upgraded = []
    for dataset in datasets:
        if dataset.get("data_path") is not None:
            continue
        op = by_id.get(dataset["operation_id"])
        if not op:
            continue
        suggested, _ = suggested_datasets([op])
        if len(suggested) != 1 or not suggested[0].data_path:
            continue
        dataset["data_path"] = suggested[0].data_path
        if dataset["pagination"]["mode"] == "none" and suggested[0].pagination.mode != "none":
            dataset["pagination"] = suggested[0].pagination.model_dump()
        upgraded.append(dataset["name"])
    return upgraded


def suggested_datasets(ops: list[dict], existing: list[dict] | None = None) -> tuple[list[Dataset], list[dict]]:
    """Map GETs whose JSON response and paging are documented enough.

    No HTTP request is made here. Unsupported operations remain discoverable.
    """
    existing = existing or []
    mapped_ids = {item["operation_id"] for item in existing}
    names = {item["name"].lower() for item in existing}
    selected: list[Dataset] = []
    skipped: list[dict] = []
    for op in ops:
        if op["method"] != "GET" or op["operation_id"] in mapped_ids:
            continue
        reason = None
        schema = _combined_schema(op.get("response_schema") or {})
        if schema.get("type") not in {"array", "object"}:
            reason = "Resposta JSON não documentada como objeto ou lista"
        elif any(p.get("required") and p.get("in") in {"path", "query"} and
                 p.get("type") not in {"string", "integer", "number", "boolean"} and
                 not (p.get("in") == "query" and p.get("type") == "array" and p.get("items_type") == "string")
                 for p in op["parameters"]):
            reason = "Parâmetro obrigatório precisa de configuração manual"
        elif not op["path"].startswith("/") or any(part == ".." for part in op["path"].split("/")):
            reason = "Caminho GET inválido"
        properties = schema.get("properties") or {}
        arrays = _record_arrays(schema)
        paging_params = {p["name"].lower(): p for p in op["parameters"] if p.get("in") == "query" and p.get("name")}
        page_key = next((key for key in ("page", "page_number", "page_num", "pagina") if key in paging_params), None)
        size_key = next((key for key in ("limit", "page_size", "per_page", "size", "limite") if key in paging_params), None)
        pagination = Pagination(mode="none")
        cursor_key = "after" if "after" in paging_params else None
        paging_schema = properties.get("paging") or {}
        cursors_schema = (paging_schema.get("properties") or {}).get("cursors") or {}
        has_after_cursor = "after" in (cursors_schema.get("properties") or {})
        if cursor_key and size_key and arrays and has_after_cursor:
            size = paging_params[size_key]
            pagination = Pagination(mode="cursor", cursor_param=paging_params[cursor_key]["name"],
                                    cursor_path="paging.cursors.after", size_param=size["name"],
                                    size=size.get("default") if isinstance(size.get("default"), int) and 1 <= size["default"] <= 1000 else 100)
        elif page_key and size_key and (schema.get("type") == "array" or arrays):
            page = paging_params[page_key]
            size = paging_params[size_key]
            pagination = Pagination(mode="page", page_param=page["name"], size_param=size["name"],
                                    start_page=page.get("default") if isinstance(page.get("default"), int) else 1,
                                    size=size.get("default") if isinstance(size.get("default"), int) and 1 <= size["default"] <= 1000 else 100)
        elif any(re.search(r"(?:page|limit|size|offset|cursor|next)", key, re.I) for key in paging_params):
            reason = reason or "Paginação precisa de configuração manual"
        if not reason and len(arrays) > 1:
            reason = "Várias listas na resposta; selecione o caminho dos registros"
        if reason:
            skipped.append({"operation_id": op["operation_id"], "path": op["path"], "reason": reason})
            continue
        data_path = arrays[0] if arrays else None
        parts = []
        for segment in op["path"].strip("/").split("/"):
            parameter = segment.startswith("{") and segment.endswith("}")
            part = ("by_" + segment[1:-1]) if parameter else segment
            parts.append(re.sub(r"[^A-Za-z0-9_]", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", part)).lower())
        base = "_".join(parts).strip("_") or "api_result"
        if not re.match(r"[A-Za-z_]", base):
            base = "_" + base
        name = base
        suffix = 2
        while name.lower() in names:
            name = f"{base}_{suffix}"
            suffix += 1
        names.add(name.lower())
        selected.append(Dataset(name=name, operation_id=op["operation_id"], data_path=data_path, pagination=pagination))
    return selected, skipped


class Catalog:
    def __init__(self, root: Path | None = None, drive_store: DriveStore | None = None):
        self.root = root or Path(os.getenv("LIVE_API_CATALOG_DIR", ".live_api"))
        self.drive_store = drive_store if drive_store is not None else (configured_store() if root is None else None)
        self._write_lock = RLock()

    def _folder(self, user: str) -> Path:
        return self.root / hashlib.sha256(user.encode()).hexdigest()

    def _source_artifact(self, user: str, source_id: str) -> str:
        return f"source-{hashlib.sha256(user.encode()).hexdigest()}-{source_id}"

    def list(self, user: str) -> list[dict]:
        folder = self._folder(user)
        if self.drive_store:
            prefix = self._source_artifact(user, "")
            remote = set(self.drive_store.names(prefix))
            folder.mkdir(parents=True, exist_ok=True)
            for path in folder.glob("*.json"):
                if self._source_artifact(user, path.stem) not in remote:
                    self.drive_store.write(self._source_artifact(user, path.stem), path.read_bytes())
            for artifact in remote:
                source_id = artifact[len(prefix):]
                if re.fullmatch(r"[0-9a-f]{32}", source_id):
                    payload = self.drive_store.read(artifact)
                    if payload is not None:
                        (folder / f"{source_id}.json").write_bytes(payload)
        if not folder.exists():
            return []
        # Upgrade older imports on first read. This is idempotent and keeps
        # every user-configured dataset unchanged.
        return [self.auto_map(user, path.stem)[0] for path in folder.glob("*.json")]

    def get(self, user: str, source_id: str) -> dict | None:
        if not re.fullmatch(r"[0-9a-f]{32}", source_id):
            return None
        path = self._folder(user) / f"{source_id}.json"
        if not path.exists() and self.drive_store:
            payload = self.drive_store.read(self._source_artifact(user, source_id))
            if payload is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def create(self, user: str, source: SourceInput) -> dict:
        public_https_url(source.base_url)
        if source.spec_url:
            public_https_url(source.spec_url)
        if len(json.dumps(source.spec).encode("utf-8")) > 2_000_000:
            raise ValueError("Especificação excede 2 MB")
        if urlparse(source.base_url).query or urlparse(source.base_url).fragment:
            raise ValueError("URL base não pode conter query ou fragmento")
        ops = operations(source.spec)
        by_id = {op["operation_id"]: op for op in ops}
        if len(by_id) != len(ops):
            raise ValueError("operationId duplicado na especificação")
        names = set()
        for dataset in source.datasets:
            op = by_id.get(dataset.operation_id)
            if not op or op["method"] != "GET":
                raise ValueError(f"Operação GET não encontrada: {dataset.operation_id}")
            if not op["path"].startswith("/") or any(segment == ".." for segment in op["path"].split("/")) or "?" in op["path"] or "#" in op["path"]:
                raise ValueError("Caminho de operação inválido")
            if dataset.name.lower() in names:
                raise ValueError("Nomes de dataset duplicados")
            names.add(dataset.name.lower())
        if source.auth.get("kind") not in {"none", "api_key", "basic_auth", "oauth2_generic", "oauth2_client_credentials"}:
            raise ValueError("Tipo de autenticação não suportado")
        if source.auth.get("kind") == "api_key" and source.auth.get("send_as", "header") != "header":
            raise ValueError("Live SQL aceita API Key apenas em header")
        allowed_auth_fields = {"kind", "key_env", "key_value", "header_name", "send_as", "key_prefix", "username_env", "password_env", "client_id_env", "client_secret_env", "token_url_env", "redirect_uri_env", "scope_env", "tenant_id_env"}
        if set(source.auth) - allowed_auth_fields:
            raise ValueError("Campo de autenticação não suportado")
        validate_auth_envs(source.auth)
        if source.auth.get("kind") == "api_key" and not (source.auth.get("key_env") or source.auth.get("key_value")):
            raise ValueError("Informe a API Key ou sua variável de ambiente")
        if "key_value" in source.auth and (source.auth.get("kind") != "api_key" or not isinstance(source.auth["key_value"], str) or not 1 <= len(source.auth["key_value"]) <= 4096):
            raise ValueError("API Key inválida")
        if source.auth.get("kind") == "basic_auth" and not (source.auth.get("username_env") and source.auth.get("password_env")):
            raise ValueError("Informe as variáveis de usuário e senha")
        if source.auth.get("kind") == "oauth2_client_credentials" and not all(source.auth.get(field) for field in ("client_id_env", "client_secret_env", "token_url_env")):
            raise ValueError("Informe variáveis de Client ID, Client Secret e Token URL para OAuth2")
        if source.auth.get("kind") == "oauth2_generic":
            if set(source.auth) != {"kind"}:
                raise ValueError("OAuth2 do tenant utiliza apenas a configuração já salva no backend")
            from core.live_api.tenant_oauth import tenant_oauth_settings
            tenant_oauth_settings(source.tenant_id, source.base_url)
        if source.auth.get("header_name") and not re.fullmatch(r"[A-Za-z0-9-]+", source.auth["header_name"]):
            raise ValueError("Nome do header inválido")
        if source.auth.get("key_prefix", "") not in {"", "Bearer ", "Token "}:
            raise ValueError("Prefixo de autenticação permitido: Bearer ou Token")
        record = source.model_dump()
        if record["auth"].get("key_value"):
            record["auth"]["key_ciphertext"] = _cipher().encrypt(record["auth"].pop("key_value").encode()).decode()
        record.update({"id": uuid4().hex, "operations": ops})
        _upgrade_wrapped_datasets(ops, record["datasets"])
        automatic, _ = suggested_datasets(ops, record["datasets"])
        record["datasets"].extend(item.model_dump() for item in automatic)
        self._write(user, record["id"], record)
        return record

    def update(self, user: str, source_id: str, update: SourceUpdate) -> dict:
        with self._write_lock:
            current = self.get(user, source_id)
            if current is None:
                raise ValueError("Fonte não encontrada")
            auth = dict(update.auth)
            if auth.get("kind") == "api_key" and not auth.get("key_value") and not auth.get("key_env") and current["auth"].get("key_ciphertext"):
                auth["key_value"] = "preserved-key-placeholder"
                preserve_key = True
            else:
                preserve_key = False
            # Validate the complete source without writing a second record.
            candidate = SourceInput(name=update.name, tenant_id=update.tenant_id, base_url=update.base_url,
                                    spec=current["spec"], auth=auth, datasets=update.datasets)
            validated = self._validated_record(candidate)
            if preserve_key:
                validated["auth"].pop("key_ciphertext", None)
                validated["auth"]["key_ciphertext"] = current["auth"]["key_ciphertext"]
            current.update({key: validated[key] for key in ("name", "tenant_id", "base_url", "auth", "datasets")})
            self._write(user, source_id, current)
            return current

    def _validated_record(self, source: SourceInput) -> dict:
        # Reuse create's validation path against a temporary catalog so no
        # invalid edit can replace the existing source.
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            return Catalog(Path(folder)).create("validation", source)

    def _write(self, user: str, source_id: str, record: dict) -> None:
        path = self._folder(user) / f"{source_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if self.drive_store:
            self.drive_store.write(self._source_artifact(user, source_id), data)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(path)

    def add_dataset(self, user: str, source_id: str, dataset: Dataset) -> dict:
        current = self.get(user, source_id)
        if current is None:
            raise ValueError("Fonte não encontrada")
        op = next((item for item in current["operations"] if item["operation_id"] == dataset.operation_id), None)
        if not op or op["method"] != "GET":
            raise ValueError("Operação GET não encontrada")
        if not op["path"].startswith("/") or any(segment == ".." for segment in op["path"].split("/")) or "?" in op["path"] or "#" in op["path"]:
            raise ValueError("Caminho de operação inválido")
        if any(item["operation_id"] == dataset.operation_id for item in current["datasets"]):
            raise ValueError("Operação já configurada")
        if any(item["name"].lower() == dataset.name.lower() for item in current["datasets"]):
            raise ValueError("Nome SQL já utilizado")
        current["datasets"].append(dataset.model_dump())
        _upgrade_wrapped_datasets(current["operations"], current["datasets"])
        self._write(user, source_id, current)
        return current

    def auto_map(self, user: str, source_id: str) -> tuple[dict, dict]:
        with self._write_lock:
            current = self.get(user, source_id)
            if current is None:
                raise ValueError("Fonte não encontrada")
            refreshed_operations = operations(current["spec"])
            metadata_changed = current["operations"] != refreshed_operations
            if metadata_changed:
                current["operations"] = refreshed_operations
            upgraded = _upgrade_wrapped_datasets(current["operations"], current["datasets"])
            selected, skipped = suggested_datasets(current["operations"], current["datasets"])
            if selected or metadata_changed or upgraded:
                current["datasets"].extend(item.model_dump() for item in selected)
                self._write(user, source_id, current)
            return current, {"added": [item.name for item in selected], "upgraded": upgraded, "skipped": skipped}

    def sync(self, user: str, source_id: str, spec: dict, spec_url: str | None = None) -> tuple[dict, dict]:
        current = self.get(user, source_id)
        if current is None:
            raise ValueError("Fonte não encontrada")
        new_ops = operations(spec)
        before = {op["operation_id"] for op in current["operations"]}
        after = {op["operation_id"] for op in new_ops}
        missing = {dataset["operation_id"] for dataset in current["datasets"]} - after
        if missing:
            raise ValueError("Sincronização removeria operações mapeadas: " + ", ".join(sorted(missing)))
        for dataset in current["datasets"]:
            op = next(op for op in new_ops if op["operation_id"] == dataset["operation_id"])
            if op["method"] != "GET" or not op["path"].startswith("/") or any(segment == ".." for segment in op["path"].split("/")):
                raise ValueError("Sincronização alteraria uma operação GET mapeada")
        current["spec"] = spec
        if spec_url:
            public_https_url(spec_url)
            current["spec_url"] = spec_url
        current["operations"] = new_ops
        _upgrade_wrapped_datasets(new_ops, current["datasets"])
        automatic, _ = suggested_datasets(new_ops, current["datasets"])
        current["datasets"].extend(item.model_dump() for item in automatic)
        self._write(user, source_id, current)
        return current, {"added": sorted(after - before), "removed": sorted(before - after), "unchanged": len(after & before)}
