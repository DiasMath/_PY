"""Scoped access to an existing tenant's Authorization Code OAuth connection."""

from __future__ import annotations

import os
import re
import hashlib
from pathlib import Path

from dotenv import dotenv_values

from core.auth.oauth2_client import OAuth2Client, TokenPersistenceError
from core.env import ROOT_DIR
from core.live_api.drive_store import DriveStore, configured_store
from core.live_api.http import post as pinned_https_post, public_address


def _artifact(tenant_id: str, kind: str) -> str:
    return f"tenant-{hashlib.sha256(tenant_id.encode()).hexdigest()}-{kind}"


def _restore_or_migrate(store: DriveStore | None, artifact: str, path: Path) -> None:
    if store is None:
        return
    saved = store.read(artifact)
    if not path.is_file():
        if saved is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(saved)
    else:
        current = path.read_bytes()
        if current != saved:
            store.write(artifact, current)


class DriveOAuth2Client(OAuth2Client):
    def __init__(self, *args, drive_store: DriveStore, drive_artifact: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.drive_store = drive_store
        self.drive_artifact = drive_artifact

    def _save_tokens(self, token_data):
        super()._save_tokens(token_data)
        try:
            self.drive_store.write(self.drive_artifact, self.cache_path.read_bytes())
        except Exception as exc:
            raise TokenPersistenceError("Token renovado, mas não foi salvo no Google Drive") from exc


def tenant_oauth_settings(tenant_id: str, base_url: str) -> tuple[dict, Path]:
    if not re.fullmatch(r"[A-Za-z_0-9-]{1,64}", tenant_id):
        raise ValueError("Tenant OAuth2 inválido")
    tenants_root = Path(os.getenv("LIVE_API_TENANTS_DIR") or ROOT_DIR / "tenants").resolve()
    config = tenants_root / tenant_id / "config" / ".env"
    _restore_or_migrate(configured_store(), _artifact(tenant_id, "config"), config)
    if not config.resolve().is_relative_to(tenants_root) or not config.is_file():
        raise ValueError("Configuração OAuth2 do tenant não encontrada")
    values = dotenv_values(config)
    expected_base = values.get("API_BASE_URL")
    if not expected_base or base_url.rstrip("/") != expected_base.rstrip("/"):
        raise ValueError("A URL base da conexão deve coincidir com API_BASE_URL do tenant")
    required = ("OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET", "OAUTH_TOKEN_URL", "OAUTH_REDIRECT_URI")
    if any(not values.get(name) for name in required):
        raise ValueError("Configuração OAuth2 do tenant incompleta")
    client_id = values["OAUTH_CLIENT_ID"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", client_id):
        raise ValueError("Client ID OAuth2 inválido")
    secrets_root = Path(os.getenv("LIVE_API_SECRETS_DIR") or ROOT_DIR / ".secrets").resolve()
    cache = secrets_root / f"oauth2_tokens_{client_id}.json"
    return values, cache


def tenant_oauth_client(tenant_id: str, base_url: str) -> OAuth2Client:
    values, cache = tenant_oauth_settings(tenant_id, base_url)
    store = configured_store()
    artifact = _artifact(tenant_id, "tokens")
    _restore_or_migrate(store, artifact, cache)
    if not cache.is_file():
        raise ValueError("Tenant sem tokens OAuth2. Autorize a conexão com scripts/oauth2_setup.py")
    public_address(values["OAUTH_TOKEN_URL"])
    constructor = DriveOAuth2Client if store else OAuth2Client
    return constructor(
        token_url=values["OAUTH_TOKEN_URL"],
        client_id=values["OAUTH_CLIENT_ID"],
        client_secret=values["OAUTH_CLIENT_SECRET"],
        redirect_uri=values["OAUTH_REDIRECT_URI"],
        scope=values.get("OAUTH_SCOPE") or "",
        cache_path=cache,
        http_post=pinned_https_post,
        **({"drive_store": store, "drive_artifact": artifact} if store else {}),
    )
