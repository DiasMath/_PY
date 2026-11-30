"""Encrypted, application-private Google Drive storage for Live API artifacts.

The Render filesystem remains a disposable working directory.  Drive is the
source of truth when LIVE_API_STORAGE=drive.  Only fixed Google endpoints are
used; callers choose opaque artifact names, never URLs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from threading import RLock

import requests
from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken


DRIVE_API = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3"
TOKEN_API = "https://oauth2.googleapis.com/token"


class DriveStore:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str,
                 encryption_key: str, session: requests.Session | None = None):
        if not all((client_id, client_secret, refresh_token)) or len(encryption_key) < 32:
            raise ValueError("Configure OAuth do Google Drive e LIVE_API_INTERNAL_KEY")
        key = hashlib.sha256(b"datamat-live-drive-v1:" + encryption_key.encode()).digest()
        self.cipher = Fernet(base64.urlsafe_b64encode(key))
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.session = session or requests.Session()
        self.access_token = ""
        self.expires_at = 0.0
        self.lock = RLock()
        self.file_index: dict[str, str] = {}
        self.file_index_at = 0.0

    @classmethod
    def from_env(cls) -> "DriveStore":
        return cls(os.getenv("LIVE_API_DRIVE_CLIENT_ID", ""),
                   os.getenv("LIVE_API_DRIVE_CLIENT_SECRET", ""),
                   os.getenv("LIVE_API_DRIVE_REFRESH_TOKEN", ""),
                   os.getenv("LIVE_API_INTERNAL_KEY", ""))

    def _token(self) -> str:
        with self.lock:
            if self.access_token and time.time() < self.expires_at - 60:
                return self.access_token
            response = self.session.post(TOKEN_API, data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "refresh_token": self.refresh_token, "grant_type": "refresh_token",
            }, timeout=20)
            response.raise_for_status()
            body = response.json()
            self.access_token = body["access_token"]
            self.expires_at = time.time() + int(body.get("expires_in", 3600))
            return self.access_token

    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        if not (url.startswith(DRIVE_API + "/") or url.startswith(DRIVE_UPLOAD + "/")
                or url.startswith(DRIVE_UPLOAD + "?")):
            raise ValueError("Destino Google Drive inválido")
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = "Bearer " + self._token()
        response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
        if response.status_code == 401:
            with self.lock:
                self.access_token = ""
            headers["Authorization"] = "Bearer " + self._token()
            response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
        response.raise_for_status()
        return response

    @staticmethod
    def _name(artifact: str) -> str:
        if not artifact or len(artifact) > 180 or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in artifact):
            raise ValueError("Identificador de artefato inválido")
        return "datamat-live-" + artifact

    def _files(self) -> list[dict]:
        with self.lock:
            if time.time() - self.file_index_at < 30:
                return [{"name": name, "id": file_id} for name, file_id in self.file_index.items()]
            files = []
            page_token = None
            while True:
                params = {"spaces": "appDataFolder", "q": "'appDataFolder' in parents and trashed = false",
                          "fields": "nextPageToken,files(id,name)", "pageSize": 1000}
                if page_token:
                    params["pageToken"] = page_token
                payload = self._request("GET", DRIVE_API + "/files", params=params).json()
                files.extend(payload.get("files", []))
                page_token = payload.get("nextPageToken")
                if not page_token:
                    self.file_index = {item["name"]: item["id"] for item in files if "name" in item and "id" in item}
                    self.file_index_at = time.time()
                    return files

    def names(self, prefix: str) -> list[str]:
        full = self._name(prefix)
        return [item["name"][len("datamat-live-"):] for item in self._files()
                if isinstance(item.get("name"), str) and item["name"].startswith(full)]

    def _file_id(self, artifact: str) -> str | None:
        name = self._name(artifact)
        return next((item["id"] for item in self._files() if item.get("name") == name), None)

    def read(self, artifact: str) -> bytes | None:
        file_id = self._file_id(artifact)
        if file_id is None:
            return None
        response = self._request("GET", DRIVE_API + "/files/" + file_id, params={"alt": "media"})
        try:
            return self.cipher.decrypt(response.content)
        except InvalidToken as exc:
            raise ValueError("Arquivo do Google Drive não pode ser lido com a chave interna atual") from exc

    def write(self, artifact: str, content: bytes) -> None:
        encrypted = self.cipher.encrypt(content)
        file_id = self._file_id(artifact)
        if len(encrypted) > 5_000_000:
            metadata = {} if file_id else {"name": self._name(artifact), "parents": ["appDataFolder"]}
            url = DRIVE_UPLOAD + ("/files/" + file_id if file_id else "/files")
            response = self._request("PATCH" if file_id else "POST", url,
                                     params={"uploadType": "resumable", "fields": "id"},
                                     headers={"Content-Type": "application/json; charset=UTF-8",
                                              "X-Upload-Content-Type": "application/octet-stream",
                                              "X-Upload-Content-Length": str(len(encrypted))},
                                     data=json.dumps(metadata).encode())
            location = response.headers.get("Location", "")
            if not location:
                raise ValueError("Google Drive não retornou sessão de upload")
            uploaded = self._request("PUT", location, headers={"Content-Type": "application/octet-stream"}, data=encrypted)
            if not file_id:
                with self.lock:
                    self.file_index[self._name(artifact)] = uploaded.json()["id"]
            return
        if file_id:
            self._request("PATCH", DRIVE_UPLOAD + "/files/" + file_id,
                          params={"uploadType": "media"}, headers={"Content-Type": "application/octet-stream"},
                          data=encrypted)
            return
        metadata = json.dumps({"name": self._name(artifact), "parents": ["appDataFolder"]}).encode()
        boundary = "datamat-live-" + os.urandom(12).hex()
        body = (b"--" + boundary.encode() + b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" +
                metadata + b"\r\n--" + boundary.encode() + b"\r\nContent-Type: application/octet-stream\r\n\r\n" +
                encrypted + b"\r\n--" + boundary.encode() + b"--\r\n")
        uploaded = self._request("POST", DRIVE_UPLOAD + "/files", params={"uploadType": "multipart", "fields": "id"},
                                 headers={"Content-Type": "multipart/related; boundary=" + boundary}, data=body)
        with self.lock:
            self.file_index[self._name(artifact)] = uploaded.json()["id"]

    def delete_prefix(self, prefix: str) -> None:
        full = self._name(prefix)
        for item in self._files():
            if str(item.get("name", "")).startswith(full):
                self._request("DELETE", DRIVE_API + "/files/" + item["id"])
                with self.lock:
                    self.file_index.pop(item["name"], None)


def configured_store() -> DriveStore | None:
    mode = os.getenv("LIVE_API_STORAGE", "local").lower()
    if mode == "local":
        return None
    if mode != "drive":
        raise ValueError("LIVE_API_STORAGE deve ser local ou drive")
    return DriveStore.from_env()
