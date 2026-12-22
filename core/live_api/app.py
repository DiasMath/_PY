from __future__ import annotations

import hmac
import os
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from core.env import load_global_env

load_global_env()
load_dotenv('.env.live')

from core.live_api.catalog import Dataset, SourceInput, SourceUpdate, fetch_spec, operations, parse_spec, suggested_datasets, public_source
from core.live_api.service import LiveService, execution_error


app = FastAPI(title="DataMat Live API SQL", docs_url=None, redoc_url=None)
service = LiveService()


def user_header(x_live_api_key: str = Header(default=""), x_live_user: str = Header(default="")) -> str:
    expected = os.getenv("LIVE_API_INTERNAL_KEY", "")
    if not expected or not x_live_user or len(x_live_user) > 128 or not hmac.compare_digest(expected, x_live_api_key):
        raise HTTPException(403, "Acesso negado")
    return x_live_user


class PreviewRequest(BaseModel):
    spec_text: str | None = None
    spec_url: str | None = None


class ExecuteRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=100_000)
    reuse: bool = False
    parameters: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded_parameters(self):
        import json
        if len(json.dumps(self.parameters).encode("utf-8")) > 10_000:
            raise ValueError("Parâmetros excedem 10 KB")
        return self


class PageRequest(ExecuteRequest):
    dataset: str = Field(min_length=1, max_length=128)
    checkpoint: dict | None = None


@app.get("/health")
def health():
    return {"status": "ok", "live_sql_version": 3}

@app.head("/health")
def health_head():
    return Response(status_code=200)


@app.post("/v1/openapi/preview")
def preview(body: PreviewRequest, user: str = Depends(user_header)):
    if bool(body.spec_text) == bool(body.spec_url):
        raise HTTPException(400, "Forneça texto ou URL da especificação")
    try:
        spec = parse_spec(body.spec_text) if body.spec_text else fetch_spec(body.spec_url or "")
        ops = operations(spec)
        suggested, skipped = suggested_datasets(ops)
        return {"spec": spec, "operations": ops, "suggested_datasets": [item.model_dump() for item in suggested], "skipped": skipped}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "Não foi possível importar a especificação") from exc


@app.get("/v1/sources")
def list_sources(user: str = Depends(user_header)):
    return [public_source(source) for source in service.catalog.list(user)]


@app.post("/v1/sources")
def create_source(body: SourceInput, user: str = Depends(user_header)):
    try:
        source = service.catalog.create(user, body)
        return public_source(source)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/v1/sources/{source_id}")
def get_source(source_id: str, user: str = Depends(user_header)):
    source = service.catalog.get(user, source_id)
    if not source:
        raise HTTPException(404, "Fonte não encontrada")
    return public_source(source)


@app.put("/v1/sources/{source_id}")
def update_source(source_id: str, body: SourceUpdate, user: str = Depends(user_header)):
    try:
        source = service.catalog.update(user, source_id, body)
        service.close_session(user, source_id)
        return public_source(source)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/v1/sources/{source_id}/endpoints")
def endpoints(source_id: str, user: str = Depends(user_header)):
    source = service.catalog.get(user, source_id)
    if not source:
        raise HTTPException(404, "Fonte não encontrada")
    return source["operations"]


@app.post("/v1/sources/{source_id}/datasets")
def add_dataset(source_id: str, body: Dataset, user: str = Depends(user_header)):
    try:
        source = service.catalog.add_dataset(user, source_id, body)
        service.close_session(user, source_id)
        return public_source(source)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/v1/sources/{source_id}/auto-map")
def auto_map(source_id: str, user: str = Depends(user_header)):
    try:
        source, summary = service.catalog.auto_map(user, source_id)
        service.close_session(user, source_id)
        return {"source": public_source(source), **summary}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/v1/sources/{source_id}/sync")
def sync_source(source_id: str, body: PreviewRequest, user: str = Depends(user_header)):
    if bool(body.spec_text) == bool(body.spec_url):
        raise HTTPException(400, "Forneça texto ou URL da especificação")
    try:
        spec = parse_spec(body.spec_text) if body.spec_text else fetch_spec(body.spec_url or "")
        source, diff = service.catalog.sync(user, source_id, spec, body.spec_url)
        service.close_session(user, source_id)
        return {"source": public_source(source), "diff": diff}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "Não foi possível sincronizar a especificação") from exc


@app.post("/v1/sources/{source_id}/execute")
def execute(source_id: str, body: ExecuteRequest, user: str = Depends(user_header)):
    try:
        execution_id = service.start(user, source_id, body.sql, body.reuse, body.parameters)
        return {"execution_id": execution_id, "status": "queued", "plan": service.get(user, execution_id)["plan"]}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/v1/sources/{source_id}/page")
def collect_page(source_id: str, body: PageRequest, user: str = Depends(user_header)):
    try:
        return service.collect_page(user, source_id, body.sql, body.dataset,
                                    body.parameters, body.checkpoint, body.reuse)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, execution_error(exc)) from exc


@app.post("/v1/sources/{source_id}/preview")
def preview_execution(source_id: str, body: ExecuteRequest, user: str = Depends(user_header)):
    try:
        return service.preview(user, source_id, body.sql, body.reuse, body.parameters)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/v1/sources/{source_id}/session")
def close_session(source_id: str, user: str = Depends(user_header)):
    try:
        service.close_session(user, source_id)
        return {"status": "closed"}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/v1/executions/{execution_id}")
def execution(execution_id: str, user: str = Depends(user_header)):
    item = service.get(user, execution_id)
    if not item:
        raise HTTPException(404, "Execução não encontrada")
    return item


@app.post("/v1/executions/{execution_id}/cancel")
def cancel(execution_id: str, user: str = Depends(user_header)):
    if not service.cancel(user, execution_id):
        raise HTTPException(404, "Execução não encontrada")
    return {"status": "cancelling"}
