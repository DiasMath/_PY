"""Stage selected local Live API sources in the encrypted production Drive.

The default mode is read-only.  --apply requires a DPAPI-protected production
LIVE_API_INTERNAL_KEY and copies Bling OAuth runtime data plus selected source
records.  Existing different artifacts are never overwritten.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import dotenv_values

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.live_api.drive_store import DriveStore
from core.live_api.tenant_oauth import _artifact as tenant_artifact
from scripts.migrate_drive_appdata import dpapi_values, transport


SOURCE_IDS = {
    "bling": "3baebf75883b479bb8f89f40c07bfb58",
    "brawl": "95121c3fc5ba452a9e9ee82a1d714ebb",
}
CONFIG_FIELDS = ("API_BASE_URL", "OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET",
                 "OAUTH_TOKEN_URL", "OAUTH_REDIRECT_URI", "OAUTH_SCOPE")
TOKEN_FIELDS = ("access_token", "refresh_token", "expires_at", "expires_in",
                "scope", "token_type")


def credential_cipher(key: str) -> Fernet:
    if len(key) < 32:
        raise ValueError("Chave interna deve ter pelo menos 32 caracteres")
    digest = hashlib.sha256(b"datamat-live-api-credentials-v1:" + key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def production_key(path: Path) -> str:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if set(payload) != {"LIVE_API_INTERNAL_KEY"}:
        raise ValueError("Arquivo DPAPI da chave interna inválido")
    script = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$cipher = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$plain = [Security.Cryptography.ProtectedData]::Unprotect(
    $cipher, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
[Console]::Out.Write([Text.Encoding]::UTF8.GetString($plain))
'''
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script],
                            input=payload["LIVE_API_INTERNAL_KEY"], text=True,
                            capture_output=True, check=True)
    key = result.stdout
    if len(key) < 32:
        raise ValueError("Chave interna inválida")
    return key


def local_source(folder: Path, source_id: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", folder.name):
        raise ValueError("Pasta da conta local inválida")
    source = json.loads((folder / f"{source_id}.json").read_text(encoding="utf-8"))
    if source.get("id") != source_id or not isinstance(source.get("spec"), dict):
        raise ValueError("Registro de fonte local inválido")
    return source


def minimal_bling_config(path: Path, tenant: str, base_url: str) -> tuple[bytes, str]:
    values = dotenv_values(path)
    if values.get("API_BASE_URL", "").rstrip("/") != base_url.rstrip("/"):
        raise ValueError("URL base Bling diverge da configuração do tenant")
    if any(not values.get(field) for field in CONFIG_FIELDS[:5]):
        raise ValueError("Configuração OAuth2 Bling incompleta")
    client_id = values["OAUTH_CLIENT_ID"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", client_id):
        raise ValueError("Client ID OAuth2 inválido")
    selected = {field: values[field] for field in CONFIG_FIELDS if values.get(field)}
    if not re.fullmatch(r"[A-Za-z_0-9-]{1,64}", tenant):
        raise ValueError("Tenant inválido")
    for value in selected.values():
        if "\n" in value or "\r" in value:
            raise ValueError("Configuração OAuth2 contém quebra de linha")
    return "".join(f"{key}={json.dumps(value, ensure_ascii=False)}\n"
                   for key, value in selected.items()).encode("utf-8"), client_id


def minimal_tokens(path: Path) -> tuple[bytes, bool]:
    tokens = json.loads(path.read_text(encoding="utf-8"))
    if not all(tokens.get(key) for key in ("access_token", "refresh_token", "expires_at")):
        raise ValueError("Cache OAuth2 Bling incompleto")
    selected = {key: tokens[key] for key in TOKEN_FIELDS if key in tokens}
    import time
    return json.dumps(selected, ensure_ascii=False).encode("utf-8"), float(tokens["expires_at"]) <= time.time()


def planned_artifacts(folder: Path, local_key: str, production_secret: str | None,
                      tenant_config: Path, tenant_tokens_dir: Path,
                      selected: set[str]) -> tuple[dict[str, bytes], bool]:
    artifacts: dict[str, bytes] = {}
    token_expired = False
    for kind in sorted(selected):
        source_id = SOURCE_IDS[kind]
        source = local_source(folder, source_id)
        auth = source.get("auth") or {}
        if kind == "brawl":
            if auth.get("kind") != "api_key" or not auth.get("key_ciphertext"):
                raise ValueError("Brawl não contém API key cifrada")
            key_value = credential_cipher(local_key).decrypt(auth["key_ciphertext"].encode())
            if production_secret:
                source["auth"]["key_ciphertext"] = credential_cipher(production_secret).encrypt(key_value).decode()
            else:
                source["auth"]["key_ciphertext"] = "<pending-production-encryption>"
        if kind == "bling":
            if auth.get("kind") != "oauth2_generic":
                raise ValueError("Bling não contém OAuth2 de tenant")
            tenant = source["tenant_id"]
            config, client_id = minimal_bling_config(tenant_config, tenant, source["base_url"])
            token_path = tenant_tokens_dir / f"oauth2_tokens_{client_id}.json"
            tokens, token_expired = minimal_tokens(token_path)
            artifacts[tenant_artifact(tenant, "config")] = config
            artifacts[tenant_artifact(tenant, "tokens")] = tokens
        artifacts[f"source-{folder.name}-{source_id}"] = json.dumps(source, ensure_ascii=False).encode("utf-8")
    return artifacts, token_expired


def equivalent(existing: bytes, expected: bytes, name: str, production_secret: str) -> bool:
    if existing == expected:
        return True
    if not name.endswith("-" + SOURCE_IDS["brawl"]):
        return False
    before, after = json.loads(existing), json.loads(expected)
    old_token = before.get("auth", {}).pop("key_ciphertext", None)
    new_token = after.get("auth", {}).pop("key_ciphertext", None)
    return (before == after and bool(old_token) and bool(new_token)
            and credential_cipher(production_secret).decrypt(old_token.encode())
            == credential_cipher(production_secret).decrypt(new_token.encode()))


def migrate(store: DriveStore, artifacts: dict[str, bytes], *, apply: bool,
            production_secret: str | None = None) -> tuple[int, int]:
    remote = {item["name"].removeprefix("datamat-live-") for item in store._files()
              if isinstance(item.get("name"), str) and item["name"].startswith("datamat-live-")}
    pending = sorted(set(artifacts) - remote)
    if not apply:
        return len(artifacts), len(pending)
    if not production_secret:
        raise ValueError("Chave interna de produção obrigatória para copiar")
    for name in sorted(set(artifacts) & remote):
        if not equivalent(store.read(name), artifacts[name], name, production_secret):
            raise ValueError(f"Artefato já existente e diferente: {name}")
    # Credentials must be available before the Bling source appears in the catalog.
    pending.sort(key=lambda name: name.startswith("source-"))
    for name in pending:
        store.write(name, artifacts[name])
        if store.read(name) != artifacts[name]:
            raise ValueError(f"Falha na verificação do artefato: {name}")
    return len(artifacts), len(pending)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-folder", type=Path, required=True)
    parser.add_argument("--local-env", type=Path, required=True)
    parser.add_argument("--drive-env", type=Path, required=True)
    parser.add_argument("--tenant-config", type=Path, required=True)
    parser.add_argument("--tenant-tokens-dir", type=Path, required=True)
    parser.add_argument("--production-key-env", type=Path)
    parser.add_argument("--include", choices=tuple(SOURCE_IDS), nargs="+", default=list(SOURCE_IDS))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.production_key_env:
        parser.error("--apply requer --production-key-env")
    local_key = dotenv_values(args.local_env).get("LIVE_API_INTERNAL_KEY") or ""
    prod_key = production_key(args.production_key_env) if args.production_key_env else None
    artifacts, token_expired = planned_artifacts(args.source_folder, local_key, prod_key,
                                                  args.tenant_config, args.tenant_tokens_dir,
                                                  set(args.include))
    drive_credentials = dpapi_values(args.drive_env)
    store = DriveStore(drive_credentials["LIVE_API_DRIVE_CLIENT_ID"],
                       drive_credentials["LIVE_API_DRIVE_CLIENT_SECRET"],
                       drive_credentials["LIVE_API_DRIVE_REFRESH_TOKEN"],
                       prod_key) if prod_key else transport(drive_credentials)
    owners = {match.group(1) for item in store._files()
              if (match := re.fullmatch(r"datamat-live-source-([0-9a-f]{64})-[0-9a-f]{32}",
                                       str(item.get("name", ""))))}
    if owners and owners != {args.source_folder.name}:
        raise ValueError("Conta local diverge da conta existente no Drive de produção")
    total, pending = migrate(store, artifacts, apply=args.apply, production_secret=prod_key)
    print(f"Artefatos preparados: {total}; {'copiados' if args.apply else 'a copiar'}: {pending}")
    if token_expired:
        print("Aviso: access token local do Bling expirou; produção precisará renová-lo.")


if __name__ == "__main__":
    main()
