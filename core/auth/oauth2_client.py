from __future__ import annotations
import json
import time
import threading
import os
import tempfile
from contextlib import contextmanager
import requests
import logging
from pathlib import Path
from typing import Dict, Any, Optional

# Importa as exceções padronizadas
from core.errors.exceptions import AuthenticationError, ConfigurationError, InvalidGrantError
from core.auth.base import BaseAuthClient

log = logging.getLogger(__name__)


class TokenPersistenceError(AuthenticationError):
    """Refresh aceito pelo servidor, mas os novos tokens não foram persistidos."""


class OAuth2Client(BaseAuthClient):
    """
    Cliente genérico para fluxo Authorization Code (OAuth2).
    Gerencia troca de código, refresh automático e persistência de tokens em arquivo.

    Herda de BaseAuthClient — implementa todos os métodos abstratos.
    """

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scope: str = "",
        cache_path: Path = Path(".secrets/tokens.json"),
        http_post=None,
    ):
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scope = scope
        self.cache_path = Path(cache_path)
        self._http_post = http_post
        
        # Buffer de segurança: Renova o token se faltar menos de X segundos para expirar
        # 300 segundos = 5 minutos.
        self.expiry_buffer = 300

        # Keepalive: renova token em background antes de expirar
        self._keepalive_interval = 18000  # 5 horas em segundos
        self._keepalive_thread: Optional[threading.Thread] = None

        # Flag de refresh permanentemente falhou (cascata)
        self._refresh_token_invalid = False
        self._rejected_refresh_token: Optional[str] = None

        # Validação básica
        if not self.client_id or not self.client_secret:
            raise ConfigurationError("OAuth2Client: client_id e client_secret são obrigatórios.")

    def check_health(self) -> bool:
        """
        Valida se o token está acessível e não expirado.

        Pré-validação antes de iniciar batch/job.
        Se o token expirou mas o refresh token é válido, renova automaticamente.
        Se o refresh token também expirou, levanta AuthenticationError.

        Também inicia a thread de keepalive para renovar o token em background.
        """
        tokens = self._load_tokens()
        
        if not tokens:
            raise AuthenticationError(
                f"Nenhum token encontrado em {self.cache_path}. "
                f"Realize o fluxo de autorização manual."
            )
        
        expires_at = tokens.get("expires_at", 0)
        now = time.time()
        remaining_seconds = expires_at - now
        
        # Log informativo sobre o estado do token
        if remaining_seconds > self.expiry_buffer:
            remaining_minutes = int(remaining_seconds / 60)
            log.info(
                f"🔑 Token válido. Expira em {remaining_minutes} minutos "
                f"({self.cache_path.name})."
            )
        elif remaining_seconds > 0:
            remaining_minutes = int(remaining_seconds / 60)
            log.info(
                f"⏰ Token expira em {remaining_minutes} minutos. "
                f"Renovando automaticamente..."
            )
        else:
            expired_minutes = int(abs(remaining_seconds) / 60)
            log.warning(
                f"⚠️ Token expirado há {expired_minutes} minutos. "
                f"Tentando refresh..."
            )
        
        # Valida/renova o token
        self.ensure_access_token()

        # Inicia keepalive para renovar em background durante batches longos
        self.start_keepalive()

        return True

    def ensure_access_token(self) -> str:
        """
        Retorna um Access Token válido.
        1. Tenta carregar do cache.
        2. Verifica se expirou (considerando o buffer).
        3. Se expirou, tenta Refresh com retry (3 tentativas + backoff).
        4. Se o refresh_token está permanentemente inválido, falha rápido.
        """
        tokens = self._load_tokens()
        if tokens.get("access_token") and time.time() < tokens.get("expires_at", 0) - self.expiry_buffer:
            return tokens["access_token"]
        return self._refresh_safely()

    @contextmanager
    def _cache_lock(self):
        """Serializa refreshes entre threads e processos que compartilham o cache."""
        lock_path = self.cache_path.with_name(self.cache_path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "a+b") as lock_file:
            if os.name == "nt":
                import msvcrt
                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                deadline = time.monotonic() + 90
                while True:
                    try:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise AuthenticationError("Timeout aguardando lock do cache OAuth2")
                        time.sleep(0.1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock_file, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file, fcntl.LOCK_UN)

    def _refresh_safely(self, *, stale_access_token: Optional[str] = None,
                        force: bool = False, explicit_refresh_token: Optional[str] = None) -> str:
        with self._cache_lock():
            tokens = self._load_tokens()
            if tokens.get("access_token") and (
                (stale_access_token and tokens["access_token"] != stale_access_token
                 and time.time() < tokens.get("expires_at", 0) - self.expiry_buffer)
                or (not force and time.time() < tokens.get("expires_at", 0) - self.expiry_buffer)
            ):
                return tokens["access_token"]

            refresh_token = explicit_refresh_token or tokens.get("refresh_token")
            if not refresh_token:
                raise AuthenticationError("Token expirado e sem refresh_token disponível. Necessário re-autenticar.")
            if self._refresh_token_invalid:
                if self._rejected_refresh_token is None or refresh_token == self._rejected_refresh_token:
                    raise InvalidGrantError("invalid_grant: Refresh token rejeitado. Reautorize com scripts/oauth2_setup.py.")
                self._refresh_token_invalid = False
                self._rejected_refresh_token = None

            last_error = None
            for attempt in range(3):
                # Um refresh anterior pode ter gravado novos tokens; não reutilize um valor obsoleto.
                current = self._load_tokens()
                if current.get("refresh_token") and not explicit_refresh_token:
                    refresh_token = current["refresh_token"]
                try:
                    new_tokens = self._do_refresh(refresh_token)
                    self._refresh_token_invalid = False
                    self._rejected_refresh_token = None
                    return new_tokens["access_token"]
                except AuthenticationError as e:
                    if isinstance(e, TokenPersistenceError):
                        # O servidor já consumiu o refresh token: nunca repetir com o antigo.
                        raise
                    if isinstance(e, InvalidGrantError):
                        updated = self._load_tokens()
                        if updated.get("refresh_token") and updated["refresh_token"] != refresh_token:
                            if updated.get("access_token"):
                                return updated["access_token"]
                            refresh_token = updated["refresh_token"]
                            continue
                        self._refresh_token_invalid = True
                        self._rejected_refresh_token = refresh_token
                        raise
                    last_error = e
                except Exception as e:
                    last_error = e
                if attempt < 2:
                    delay = 2 ** attempt
                    log.warning(f"⏳ Refresh falhou (tentativa {attempt + 1}/3). Retry em {delay}s...")
                    time.sleep(delay)
            raise AuthenticationError(f"Falha ao renovar token após 3 tentativas: {last_error}")

    def refresh_if_stale(self, used_access_token: str) -> str:
        """Após um 401, reutiliza token já rotacionado ou renova uma única vez."""
        return self._refresh_safely(stale_access_token=used_access_token, force=True)

    def _do_refresh(self, refresh_token: str) -> Dict[str, Any]:
        """
        Executa o refresh do token (chamado por ensure_access_token com retry).
        """
        log.info("🔄 Executando Refresh Token...")

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token
        }
        
        auth = requests.auth.HTTPBasicAuth(self.client_id, self.client_secret)
        
        try:
            response = (self._http_post or requests.post)(self.token_url, data=payload, auth=auth, timeout=15)

            if response.status_code in [400, 401]:
                try:
                    error = response.json().get("error", "")
                    if isinstance(error, dict):
                        error = error.get("type", "")
                except (ValueError, AttributeError):
                    error = ""
                if error == "invalid_grant":
                    raise InvalidGrantError(
                        "invalid_grant: Refresh token rejeitado. Reautorize com scripts/oauth2_setup.py."
                    )
                raise AuthenticationError(f"Refresh OAuth2 rejeitado (HTTP {response.status_code}, erro: {error or 'desconhecido'}).")
            
            response.raise_for_status()

            try:
                data = response.json()
                if not isinstance(data, dict) or not data.get("access_token"):
                    raise ValueError("Resposta sem access_token")
            except ValueError as e:
                raise TokenPersistenceError("Refresh aceito, mas resposta de tokens inválida") from e
            self._save_tokens(data)
            log.info("✅ Token renovado com sucesso.")
            return data

        except AuthenticationError:
            raise
        except requests.exceptions.RequestException as e:
            msg = f"Erro de conexão no Refresh: {e}"
            if e.response is not None:
                msg += f" | Resposta: {e.response.text}"
            raise AuthenticationError(msg) from e

    def exchange_code(self, code: str) -> Dict[str, Any]:
        """
        Passo 2 do OAuth: Troca o 'Authorization Code' (recebido no callback)
        pelos tokens definitivos (Access + Refresh).
        """
        log.info("🔄 Trocando Authorization Code por Tokens...")
        
        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
        }
        
        auth = requests.auth.HTTPBasicAuth(self.client_id, self.client_secret)
        
        try:
            response = (self._http_post or requests.post)(self.token_url, data=payload, auth=auth, timeout=15)
            response.raise_for_status()
            
            data = response.json()
            with self._cache_lock():
                self._save_tokens(data)
            return data

        except requests.exceptions.RequestException as e:
            msg = f"Falha na troca de código: {e}"
            if e.response is not None:
                msg += f" | Resposta: {e.response.text}"
            raise AuthenticationError(msg) from e

    def refresh(self, refresh_token: str = None) -> Dict[str, Any]:
        """
        Usa o Refresh Token para obter um novo Access Token sem interação do usuário.
        Método público — usa _do_refresh internamente.
        """
        access_token = self._refresh_safely(force=True, explicit_refresh_token=refresh_token)
        tokens = self._load_tokens()
        return tokens if tokens.get("access_token") == access_token else {"access_token": access_token}

    def start_keepalive(self) -> None:
        """
        Inicia thread daemon que renova o token em background a cada 5 horas.
        Previne que o token expire durante batches longos.
        """
        if self._keepalive_thread and self._keepalive_thread.is_alive():
            return

        self._keepalive_thread = threading.Thread(
            target=self._keepalive_loop,
            daemon=True,
            name="OAuth2Keepalive"
        )
        self._keepalive_thread.start()
        log.info(f"[Keepalive] Thread iniciada (intervalo: {self._keepalive_interval // 3600}h)")

    def _keepalive_loop(self) -> None:
        """
        Loop de keepalive: renova o token periodicamente em background.
        Roda como daemon thread — para automaticamente quando o programa principal termina.
        """
        while True:
            time.sleep(self._keepalive_interval)
            try:
                self.ensure_access_token()
                log.debug("[Keepalive] Token conferido em background")
            except AuthenticationError as e:
                log.warning(f"[Keepalive] ⚠️ Falha ao renovar token: {e}")
            except Exception as e:
                log.warning(f"[Keepalive] ⚠️ Erro inesperado: {e}")

    def _save_tokens(self, token_data: Dict[str, Any]):
        """
        Salva os tokens no arquivo JSON, calculando o tempo absoluto de expiração.
        """
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        
        expires_in = token_data.get("expires_in", 3600)
        token_data["expires_at"] = time.time() + int(expires_in)
        
        if "refresh_token" not in token_data:
            old = self._load_tokens()
            if old and "refresh_token" in old:
                token_data["refresh_token"] = old["refresh_token"]
                log.debug("Preservando refresh_token antigo (API não retornou um novo).")

        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_path.parent,
                                             prefix=self.cache_path.name + ".", suffix=".tmp", delete=False) as f:
                temp_path = f.name
                json.dump(token_data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, self.cache_path)
            log.debug(f"Tokens salvos em {self.cache_path}")
        except (OSError, TypeError, ValueError) as e:
            raise TokenPersistenceError(f"Falha ao salvar cache de tokens: {e}") from e
        finally:
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)

    def _load_tokens(self) -> Dict[str, Any]:
        """Lê o JSON de tokens."""
        if not self.cache_path.exists():
            return {}
        
        try:
            with open(self.cache_path, "r") as f:
                return json.load(f)
        except json.JSONDecodeError:
            log.warning(f"Cache de token corrompido em {self.cache_path}. Ignorando.")
            return {}
