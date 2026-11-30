"""Obtain a Google Drive appDataFolder refresh token on the operator's computer.

Usage: python scripts/google_drive_authorize.py --client-secrets C:\\path\\client_secret.json
The downloaded Desktop OAuth client JSON is read locally and never uploaded.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests


SCOPE = "https://www.googleapis.com/auth/drive.appdata"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def authorize(client_file: Path) -> None:
    config = json.loads(client_file.read_text(encoding="utf-8"))["installed"]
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
        print("Abrindo a autorização do Google no navegador...")
        webbrowser.open(url)
        if not completed.wait(300):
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
    print("\nConfigure estes valores como variáveis secretas no Render; não os envie pelo chat:")
    print("LIVE_API_DRIVE_CLIENT_ID=" + client_id)
    print("LIVE_API_DRIVE_CLIENT_SECRET=" + client_secret)
    print("LIVE_API_DRIVE_REFRESH_TOKEN=" + refresh_token)
    print("LIVE_API_STORAGE=drive")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-secrets", type=Path, required=True)
    authorize(parser.parse_args().client_secrets)
