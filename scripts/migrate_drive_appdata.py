"""Copy encrypted Live API artifacts between Google Drive OAuth applications.

Run on Windows with two DPAPI files produced by google_drive_authorize.py.
The source app remains unchanged. By default, this only reports how many
artifacts would be copied; pass --apply to copy and verify them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.live_api.drive_store import DRIVE_API, DRIVE_UPLOAD, DriveStore


PREFIX = "datamat-live-"
TRANSPORT_KEY = "migration-transport-only-0123456789abcdef"


def dpapi_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise FileNotFoundError(path)
    powershell = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$encrypted = [Console]::In.ReadToEnd() | ConvertFrom-Json
$values = @{}
foreach ($entry in $encrypted.PSObject.Properties) {
    $plain = [Security.Cryptography.ProtectedData]::Unprotect(
        [Convert]::FromBase64String([string]$entry.Value),
        $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
    $values[$entry.Name] = [Text.Encoding]::UTF8.GetString($plain)
}
$values | ConvertTo-Json -Compress
'''
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", powershell],
        input=path.read_text(encoding="utf-8"), text=True,
        capture_output=True, check=True,
    )
    values = json.loads(result.stdout)
    required = ("LIVE_API_DRIVE_CLIENT_ID", "LIVE_API_DRIVE_CLIENT_SECRET", "LIVE_API_DRIVE_REFRESH_TOKEN")
    if not all(isinstance(values.get(key), str) and values[key] for key in required):
        raise ValueError("Arquivo DPAPI não contém credenciais válidas do Drive")
    return values


def transport(values: dict[str, str]) -> DriveStore:
    return DriveStore(values["LIVE_API_DRIVE_CLIENT_ID"],
                      values["LIVE_API_DRIVE_CLIENT_SECRET"],
                      values["LIVE_API_DRIVE_REFRESH_TOKEN"], TRANSPORT_KEY)


def ciphertext(store: DriveStore, file_id: str) -> bytes:
    return store._request("GET", DRIVE_API + "/files/" + file_id,
                          params={"alt": "media"}).content


def upload_ciphertext(store: DriveStore, name: str, data: bytes) -> None:
    if not name.startswith(PREFIX) or len(name) > 200:
        raise ValueError("Nome de artefato inválido")
    metadata = json.dumps({"name": name, "parents": ["appDataFolder"]}).encode()
    if len(data) > 5_000_000:
        response = store._request("POST", DRIVE_UPLOAD + "/files",
                                  params={"uploadType": "resumable", "fields": "id"},
                                  headers={"Content-Type": "application/json; charset=UTF-8",
                                           "X-Upload-Content-Type": "application/octet-stream",
                                           "X-Upload-Content-Length": str(len(data))},
                                  data=metadata)
        location = response.headers.get("Location", "")
        if not location:
            raise ValueError("Google Drive não retornou sessão de upload")
        uploaded = store._request("PUT", location,
                                  headers={"Content-Type": "application/octet-stream"}, data=data)
    else:
        boundary = "datamat-live-" + hashlib.sha256(data).hexdigest()[:24]
        body = (b"--" + boundary.encode() + b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                + metadata + b"\r\n--" + boundary.encode()
                + b"\r\nContent-Type: application/octet-stream\r\n\r\n"
                + data + b"\r\n--" + boundary.encode() + b"--\r\n")
        uploaded = store._request("POST", DRIVE_UPLOAD + "/files",
                                  params={"uploadType": "multipart", "fields": "id"},
                                  headers={"Content-Type": "multipart/related; boundary=" + boundary},
                                  data=body)
    file_id = uploaded.json()["id"]
    store.file_index[name] = file_id
    if hashlib.sha256(ciphertext(store, file_id)).digest() != hashlib.sha256(data).digest():
        raise ValueError("Cópia no Drive não passou na verificação de integridade")


def migrate(source: DriveStore, target: DriveStore, *, apply: bool) -> tuple[int, int]:
    source_files = {item["name"]: item["id"] for item in source._files()
                    if item.get("name", "").startswith(PREFIX)}
    target_files = {item["name"]: item["id"] for item in target._files()
                    if item.get("name", "").startswith(PREFIX)}
    pending = sorted(source_files.keys() - target_files.keys())
    if not apply:
        return len(source_files), len(pending)
    for name in sorted(source_files.keys() & target_files.keys()):
        if hashlib.sha256(ciphertext(source, source_files[name])).digest() != hashlib.sha256(ciphertext(target, target_files[name])).digest():
            raise ValueError("Já existe arquivo diferente no destino; migração interrompida sem sobrescrever")
    for name in pending:
        upload_ciphertext(target, name, ciphertext(source, source_files[name]))
    return len(source_files), len(pending)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-env", type=Path, required=True)
    parser.add_argument("--target-env", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    old_values = dpapi_values(args.source_env)
    new_values = dpapi_values(args.target_env)
    if old_values["LIVE_API_DRIVE_CLIENT_ID"] == new_values["LIVE_API_DRIVE_CLIENT_ID"]:
        raise ValueError("Origem e destino usam o mesmo cliente OAuth")
    total, missing = migrate(transport(old_values), transport(new_values), apply=args.apply)
    print(f"Artefatos na origem: {total}; {'copiados' if args.apply else 'a copiar'}: {missing}")
