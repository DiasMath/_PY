"""Scoped access to an existing tenant's Authorization Code OAuth connection."""

from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import dotenv_values

from core.auth.oauth2_client import OAuth2Client
from core.env import ROOT_DIR
from core.live_api.http import post as pinned_https_post, public_address


def tenant_oauth_settings(tenant_id: str, base_url: str) -> tuple[dict, Path]:
    if not re.fullmatch(r"[A-Za-z_0-9-]{1,64}", tenant_id):
        raise ValueError("Tenant OAuth2 inválido")
    tenants_root = Path(os.getenv("LIVE_API_TENANTS_DIR") or ROOT_DIR / "tenants").resolve()
    config = tenants_root / tenant_id / "config" / ".env"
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
    if not cache.is_file():
        raise ValueError("Tenant sem tokens OAuth2. Autorize a conexão com scripts/oauth2_setup.py")
    public_address(values["OAUTH_TOKEN_URL"])
    return OAuth2Client(
        token_url=values["OAUTH_TOKEN_URL"],
        client_id=values["OAUTH_CLIENT_ID"],
        client_secret=values["OAUTH_CLIENT_SECRET"],
        redirect_uri=values["OAUTH_REDIRECT_URI"],
        scope=values.get("OAUTH_SCOPE") or "",
        cache_path=cache,
        http_post=pinned_https_post,
    )
