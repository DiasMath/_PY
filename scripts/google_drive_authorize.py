"""Obtain a Google Drive appDataFolder refresh token on the operator's computer.

Usage: python scripts/google_drive_authorize.py --client-secrets C:\\path\\client_secret.json
       --output-env .secrets\\live-api-drive.dpapi.json
The downloaded Desktop OAuth client JSON is read locally and never uploaded.
The refresh token is saved with Windows DPAPI and is never printed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests


SCOPE = "https://www.googleapis.com/auth/drive.appdata"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def client_settings(client_file: Path) -> dict:
    payload = json.loads(client_file.read_text(encoding="utf-8"))
    if "installed" in payload:
        return payload["installed"]
    if set(payload) != {"client_json_dpapi"}:
        raise ValueError("Cliente OAuth inválido")
    powershell = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$cipher = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$plain = [Security.Cryptography.ProtectedData]::Unprotect(
    $cipher, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
[Console]::Out.Write([Text.Encoding]::UTF8.GetString($plain))
'''
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", powershell],
        input=payload["client_json_dpapi"], text=True,
        capture_output=True, check=True,
    )
    return json.loads(result.stdout)["installed"]


def authorize(client_file: Path, output_env: Path, *, open_browser: bool = True) -> None:
    if output_env.exists():
        raise FileExistsError(f"Arquivo de saída já existe: {output_env}")
    config = client_settings(client_file)
    client_id, client_secret = config["client_id"], config["client_secret"]
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    received: dict[str, str] = {}
    completed = threading.Event()

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            query = parse_qs(urlparse(self.path).query)
            if (query.get("state") or [""])[0] == state:
                received["code"] = (query.get("code") or [""])[0]
                received["error"] = (query.get("error") or [""])[0]
                completed.set()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Autorização recebida. Volte ao terminal.".encode())

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Callback)
    redirect_uri = f"http://127.0.0.1:{server.server_port}/callback"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if open_browser:
            print("Abrindo a autorização do Google no navegador...", flush=True)
            webbrowser.open(url)
        else:
            print("Abra esta URL para autorizar o Drive:\n" + url, flush=True)
        if not completed.wait(1200):
            raise TimeoutError("Tempo de autorização esgotado")
    finally:
        server.shutdown()
        server.server_close()
    if received.get("error") or not received.get("code"):
        raise RuntimeError("O Google não autorizou o acesso ao Drive")
    response = requests.post(TOKEN_URL, data={
        "code": received["code"], "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier,
    }, timeout=30)
    response.raise_for_status()
    refresh_token = response.json().get("refresh_token")
    if not refresh_token:
        raise RuntimeError("O Google não retornou refresh token; revogue a autorização e repita")
    values = {
        "LIVE_API_DRIVE_CLIENT_ID": client_id,
        "LIVE_API_DRIVE_CLIENT_SECRET": client_secret,
        "LIVE_API_DRIVE_REFRESH_TOKEN": refresh_token,
        "LIVE_API_STORAGE": "drive",
    }
    # Windows DPAPI binds the encrypted file to the current Windows account.
    powershell = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$values = [Console]::In.ReadToEnd() | ConvertFrom-Json
$encrypted = @{}
foreach ($entry in $values.PSObject.Properties) {
    $bytes = [Text.Encoding]::UTF8.GetBytes([string]$entry.Value)
    $cipher = [Security.Cryptography.ProtectedData]::Protect(
        $bytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
    $encrypted[$entry.Name] = [Convert]::ToBase64String($cipher)
}
$encrypted | ConvertTo-Json -Compress
'''
    encrypted = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", powershell],
        input=json.dumps(values), text=True, capture_output=True, check=True,
    ).stdout
    output_env.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(output_env, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(encrypted)
        os.chmod(output_env, 0o600)
    except BaseException:
        output_env.unlink(missing_ok=True)
        raise
    print("Autorização concluída. Valores criptografados para esta conta Windows: " + str(output_env))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-secrets", type=Path, required=True)
    parser.add_argument("--output-env", type=Path, required=True,
                        help="Arquivo novo criptografado com DPAPI para as variáveis da Render")
    parser.add_argument("--no-browser", action="store_true",
                        help="Mostra a URL OAuth em vez de abrir o navegador padrão")
    args = parser.parse_args()
    authorize(args.client_secrets, args.output_env, open_browser=not args.no_browser)
