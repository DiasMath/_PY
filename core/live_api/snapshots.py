"""Durable, resumable page collection for Live SQL datasets."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from threading import Event
from uuid import uuid4

import duckdb
import pandas as pd

from core.live_api.children import child_frame, declared_columns
from core.live_api.drive_store import DriveStore


MAX_SNAPSHOT_BYTES = int(os.getenv("LIVE_API_MAX_SNAPSHOT_BYTES", str(1_000_000_000)))
MAX_SOURCE_BYTES = int(os.getenv("LIVE_API_MAX_SOURCE_BYTES", str(2_000_000_000)))
SNAPSHOT_TTL_SECONDS = int(os.getenv("LIVE_API_SNAPSHOT_TTL_SECONDS", str(7 * 86400)))


def quote_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def table_file(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:16] + ".jsonl"


def source_folder(root: Path, user: str, source_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", source_id):
        raise ValueError("Fonte inválida")
    source_hash = hashlib.sha256((user + ":" + source_id).encode()).hexdigest()[:32]
    return root / "s" / source_hash


def clear_source_snapshots(root: Path, user: str, source_id: str, drive_store: DriveStore | None = None) -> None:
    target = source_folder(root, user, source_id).resolve()
    base = (root / "s").resolve()
    if not target.is_relative_to(base):
        raise ValueError("Diretório de coleta inválido")
    if target.exists():
        shutil.rmtree(target)
    if drive_store:
        drive_store.delete_prefix("snapshot-" + target.name + "-")


def prune_source_snapshots(root: Path, user: str, source_id: str) -> None:
    """Remove expired collection folders while the caller holds the source lock."""
    base = source_folder(root, user, source_id).resolve()
    if not base.is_relative_to((root / "s").resolve()):
        raise ValueError("Diretório de coleta inválido")
    if not base.is_dir():
        return
    cutoff = time.time() - SNAPSHOT_TTL_SECONDS
    for folder in base.iterdir():
        if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        target = folder.resolve()
        if not target.is_relative_to(base):
            continue
        manifest = folder / "manifest.json"
        latest = manifest.stat().st_mtime if manifest.is_file() else folder.stat().st_mtime
        if latest < cutoff:
            shutil.rmtree(target)


def source_bytes(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file() and not path.is_symlink())


class Snapshot:
    def __init__(self, root: Path, user: str, source: dict, dataset: dict, parameters: dict,
                 drive_store: DriveStore | None = None):
        operation = next(op for op in source["operations"] if op["operation_id"] == dataset["operation_id"])
        identity = {"base_url": source["base_url"], "auth": source["auth"], "dataset": dataset,
                    "operation": operation, "parameters": parameters}
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()
        self.source_folder = source_folder(root, user, source["id"])
        self.folder = self.source_folder / digest[:32]
        self.drive_store = drive_store
        self.remote_prefix = f"snapshot-{self.source_folder.name}-{digest[:32]}-"
        self.manifest_path = self.folder / "manifest.json"
        self.state = self._read_manifest()

    def _read_manifest(self) -> dict:
        if not self.manifest_path.exists() and self.drive_store:
            saved = self.drive_store.read(self.remote_prefix + "manifest")
            if saved is not None:
                self.folder.mkdir(parents=True, exist_ok=True)
                self.manifest_path.write_bytes(saved)
        if not self.manifest_path.exists():
            return {"pages": 0, "records": 0, "cursor": None, "seen_cursors": [], "offsets": {},
                    "collection_complete": False, "complete": False}
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _write_manifest(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.manifest_path.with_suffix(".tmp")
        data = json.dumps(self.state, ensure_ascii=False).encode("utf-8")
        if self.drive_store:
            self.drive_store.write(self.remote_prefix + "manifest", data)
        temp.write_bytes(data)
        temp.replace(self.manifest_path)

    def database_path(self) -> Path | None:
        name = self.state.get("database_file")
        if self.state.get("complete") and name:
            path = self.folder / name
            if path.is_file():
                return path
        return None

    def read_page(self, table: str, page: int) -> list[dict]:
        """Read one saved page without loading the whole collection into memory."""
        name = table_file(table)[:-6] + f"-p{page}"
        local = self.folder / "chunks" / name
        data = local.read_bytes() if local.is_file() else None
        if data is None and self.drive_store:
            data = self.drive_store.read(self.remote_prefix + name)
        if data is None:
            return []
        return [json.loads(line) for line in data.splitlines() if line]

    def prepare(self, refresh: bool = False) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        if refresh and (self.state.get("pages") or self.state.get("complete")):
            self.state = {"pages": 0, "records": 0, "cursor": None, "seen_cursors": [],
                          "offsets": {}, "page_records": {}, "collection_complete": False, "complete": False}
            self._write_manifest()
            shutil.rmtree(self.folder / "chunks", ignore_errors=True)
            for previous in self.folder.glob("*.jsonl"):
                previous.unlink()
            for older in self.folder.glob("d-*.duckdb"):
                try:
                    older.unlink()
                except OSError:
                    raise ValueError("Banco da coleta anterior está em uso; tente atualizar novamente") from None
        if not refresh and self.drive_store and self.state.get("pages"):
            for filename, committed in self.state.get("offsets", {}).items():
                path = self.folder / filename
                if path.exists() and path.stat().st_size >= int(committed):
                    continue
                with path.open("wb") as stream:
                    for page in range(1, int(self.state["pages"]) + 1):
                        chunk = self.drive_store.read(self.remote_prefix + filename[:-6] + f"-p{page}")
                        if chunk is not None:
                            stream.write(chunk)
        # A crash can leave uncommitted bytes after the last durable checkpoint.
        for filename, committed in self.state.get("offsets", {}).items():
            path = self.folder / filename
            if not path.is_file() or path.stat().st_size < int(committed):
                raise ValueError("Checkpoint da coleta incompleto. Use Atualizar dados para reiniciar a coleta")
        for path in self.folder.glob("*.jsonl"):
            committed = int(self.state.get("offsets", {}).get(path.name, 0))
            with path.open("r+b") as stream:
                stream.truncate(committed)

    def append_page(self, rows: list[dict], checkpoint: dict, source: dict, dataset: dict,
                    parameters: dict, children: list[dict]) -> None:
        frame = pd.json_normalize(rows, sep="_")
        op = next(op for op in source["operations"] if op["operation_id"] == dataset["operation_id"])
        supplied = parameters.get(dataset["name"], {})
        for name, value in {**supplied.get("path", {}), **supplied.get("query", {})}.items():
            parameter = next((p for p in op["parameters"] if p["name"] == name and p["in"] in {"path", "query"}), None)
            column = f"param_{name}" if parameter and parameter.get("type") == "array" else name
            if column not in frame.columns:
                frame[column] = value
        tables = {"data": frame}
        offset = int(checkpoint["records"]) - len(rows)
        tables.update({child["name"]: child_frame(frame, child, offset) for child in children})
        offsets = dict(self.state.get("offsets", {}))
        remote_chunks = []
        for name, page_frame in tables.items():
            if page_frame.empty:
                continue
            filename = table_file(name)
            path = self.folder / filename
            with path.open("ab") as stream:
                data = page_frame.to_json(orient="records", lines=True, date_format="iso").encode("utf-8")
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                offsets[filename] = stream.tell()
            remote_chunks.append((self.remote_prefix + filename[:-6] + f"-p{checkpoint['pages']}", data))
            chunk_path = self.folder / "chunks" / (filename[:-6] + f"-p{checkpoint['pages']}")
            chunk_path.parent.mkdir(parents=True, exist_ok=True)
            chunk_path.write_bytes(data)
        if sum(offsets.values()) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Coleta excedeu o espaço permitido; aumente LIVE_API_MAX_SNAPSHOT_BYTES para continuar")
        if source_bytes(self.source_folder) > MAX_SOURCE_BYTES:
            raise ValueError("Coletas da conexão excederam o espaço permitido; remova ou atualize fontes antigas")
        if self.drive_store:
            for artifact, data in remote_chunks:
                self.drive_store.write(artifact, data)
        self.state = {**self.state, **checkpoint, "offsets": offsets,
                      "page_records": {**self.state.get("page_records", {}), str(checkpoint["pages"]): checkpoint["records"]},
                      "collection_complete": checkpoint["complete"], "complete": False}
        self._write_manifest()

    def materialize(self, source: dict, dataset: dict, children: list[dict],
                    cancelled: Event | None = None, connection_hook=None) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"d-{uuid4().hex[:12]}.duckdb"
        path = self.folder / name
        con = duckdb.connect(str(path), config={"memory_limit": "256MB", "threads": "2"})
        if connection_hook:
            connection_hook(con)
        try:
            declared, _ = declared_columns(source, dataset)
            for table, columns in [("data", sorted(declared) or ["_empty"]),
                                   *[(child["name"], [c["name"] for c in child["columns"]]) for child in children]]:
                if cancelled and cancelled.is_set():
                    raise ValueError("Execução cancelada")
                filename = table_file(table)
                jsonl = self.folder / filename
                if jsonl.exists() and jsonl.stat().st_size:
                    con.execute(f"CREATE TABLE {quote_ident(table)} AS SELECT * FROM read_ndjson_auto(?, sample_size=-1)", [str(jsonl)])
                else:
                    definitions = ", ".join(f"{quote_ident(column)} VARCHAR" for column in columns)
                    con.execute(f"CREATE TABLE {quote_ident(table)} ({definitions})")
        except Exception:
            con.close()
            if connection_hook:
                connection_hook(None)
            path.unlink(missing_ok=True)
            raise
        con.close()
        if connection_hook:
            connection_hook(None)
        if cancelled and cancelled.is_set():
            path.unlink(missing_ok=True)
            raise ValueError("Execução cancelada")
        replaceable = sum(older.stat().st_size for older in self.folder.glob("d-*.duckdb") if older != path)
        if source_bytes(self.source_folder) - replaceable > MAX_SOURCE_BYTES:
            path.unlink(missing_ok=True)
            raise ValueError("Coletas da conexão excederam o espaço permitido; remova ou atualize fontes antigas")
        self.state = {**self.state, "complete": True, "database_file": name}
        self._write_manifest()
        for older in self.folder.glob("d-*.duckdb"):
            if older != path:
                try:
                    older.unlink()
                except OSError:
                    # An already-running reader can still have the previous version open.
                    pass
        return path
