"""HTTPS requests pinned to a validated public address."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

import requests
import urllib3


def public_address(url: str) -> tuple[str, int, str]:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.fragment or parsed.port == 0):
        raise ValueError("A URL deve usar HTTPS público, sem credenciais embutidas")
    port = parsed.port or 443
    try:
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("Não foi possível resolver o host da URL") from exc
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Endereços internos ou privados não são permitidos")
    return parsed.hostname, port, addresses[0][4][0]


def _request(method: str, url: str, *, headers=None, params=None, data=None, auth=None,
             timeout=10, max_bytes=8_000_000) -> requests.Response:
    host, port, address = public_address(url)
    prepared = requests.Request(method, url, headers=headers, params=params, data=data, auth=auth).prepare()
    parsed = urlsplit(prepared.url)
    if parsed.hostname != host or (parsed.port or 443) != port:
        raise ValueError("Destino da requisição inválido")
    target = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
    request_headers = dict(prepared.headers)
    host_header = f"[{host}]" if ":" in host else host
    request_headers["Host"] = host_header if port == 443 else f"{host_header}:{port}"
    pool = urllib3.HTTPSConnectionPool(
        address, port=port, server_hostname=host, assert_hostname=host,
        cert_reqs="CERT_REQUIRED", ca_certs=requests.certs.where(),
        retries=False, maxsize=1,
    )
    raw = None
    try:
        raw = pool.urlopen(method, target, headers=request_headers, body=prepared.body, timeout=timeout,
                           preload_content=False, redirect=False, retries=False)
        chunks, size = [], 0
        for chunk in raw.stream(65536):
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("Resposta da API excede o tamanho permitido")
            chunks.append(chunk)
        result = requests.Response()
        result.status_code = raw.status
        result.headers.update(raw.headers)
        result.url = prepared.url
        result._content = b"".join(chunks)
        if result.is_redirect:
            raise ValueError("Redirecionamento não permitido")
        return result
    except urllib3.exceptions.HTTPError as exc:
        raise requests.RequestException("Falha na conexão HTTPS") from exc
    finally:
        if raw is not None:
            raw.close()
        pool.close()


def get(url: str, *, headers=None, params=None, timeout=10, max_bytes=8_000_000) -> requests.Response:
    return _request("GET", url, headers=headers, params=params, timeout=timeout, max_bytes=max_bytes)


def post(url: str, *, data=None, headers=None, auth=None, timeout=10, max_bytes=1_000_000) -> requests.Response:
    return _request("POST", url, headers=headers, data=data, auth=auth, timeout=timeout, max_bytes=max_bytes)
