"""
Testes unitarios para core.auth.

Cobre: ApiKeyClient, BasicAuthClient, OAuth2Client, factory.
"""
import pytest
import base64
import json
import os
import threading
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch, mock_open, MagicMock
from pathlib import Path

from core.auth.api_key_client import ApiKeyClient
from core.auth.basic_auth_client import BasicAuthClient
from core.auth.oauth2_client import OAuth2Client, TokenPersistenceError
from core.auth.factory import create_auth_client, validate_auth_config
from core.errors.exceptions import ConfigurationError, AuthenticationError, InvalidGrantError


# ============================================================================
# 1. ApiKeyClient
# ============================================================================
class TestApiKeyClient:
    def test_init_stores_values(self):
        client = ApiKeyClient(api_key="abc123def456", header_name="X-Custom", send_as="query", key_prefix="Bearer ")
        assert client.api_key == "abc123def456"
        assert client.header_name == "X-Custom"
        assert client.send_as == "query"
        assert client.key_prefix == "Bearer "

    def test_init_defaults(self):
        client = ApiKeyClient(api_key="abc123def456")
        assert client.header_name == "X-API-Key"
        assert client.send_as == "header"
        assert client.key_prefix == ""

    def test_init_empty_key_raises(self):
        with pytest.raises(ConfigurationError):
            ApiKeyClient(api_key="")

    def test_init_invalid_send_as_raises(self):
        with pytest.raises(ConfigurationError):
            ApiKeyClient(api_key="abc123def456", send_as="invalid")

    def test_ensure_access_token_returns_key(self):
        client = ApiKeyClient(api_key="abc123def456")
        assert client.ensure_access_token() == "abc123def456"

    def test_ensure_access_token_with_prefix(self):
        client = ApiKeyClient(api_key="abc123def456", key_prefix="Bearer ")
        assert client.ensure_access_token() == "Bearer abc123def456"

    def test_check_health_returns_true(self):
        client = ApiKeyClient(api_key="abc123def456")
        assert client.check_health() is True

    def test_get_auth_headers_header_mode(self):
        client = ApiKeyClient(api_key="abc123def456", send_as="header")
        headers = client.get_auth_headers()
        assert headers == {"X-API-Key": "abc123def456"}

    def test_get_auth_headers_query_mode(self):
        client = ApiKeyClient(api_key="abc123def456", send_as="query")
        headers = client.get_auth_headers()
        assert headers == {}

    def test_get_auth_params_header_mode(self):
        client = ApiKeyClient(api_key="abc123def456", send_as="header")
        assert client.get_auth_params() is None

    def test_get_auth_params_query_mode(self):
        client = ApiKeyClient(api_key="abc123def456", send_as="query")
        params = client.get_auth_params()
        assert params == {"X-API-Key": "abc123def456"}

    def test_get_auth_params_query_custom_header(self):
        client = ApiKeyClient(api_key="abc123def456", send_as="query", header_name="api_key")
        params = client.get_auth_params()
        assert params == {"api_key": "abc123def456"}

    def test_mask_value_long(self):
        assert ApiKeyClient._mask_value("abcdefghijklmnop") == "abcd...mnop"

    def test_mask_value_short_returns_stars(self):
        assert ApiKeyClient._mask_value("short") == "*****"

    def test_mask_value_exact_boundary(self):
        assert ApiKeyClient._mask_value("12345678") == "********"


# ============================================================================
# 2. BasicAuthClient
# ============================================================================
class TestBasicAuthClient:
    def test_init_stores_values(self):
        client = BasicAuthClient(username="admin", password="secret123")
        assert client.username == "admin"
        assert client._password == "secret123"

    def test_init_empty_username_raises(self):
        with pytest.raises(ConfigurationError):
            BasicAuthClient(username="", password="secret123")

    def test_init_empty_password_raises(self):
        with pytest.raises(ConfigurationError):
            BasicAuthClient(username="admin", password="")

    def test_ensure_access_token_encodes_correctly(self):
        client = BasicAuthClient(username="admin", password="secret123")
        token = client.ensure_access_token()
        expected = base64.b64encode(b"admin:secret123").decode("utf-8")
        assert token == expected

    def test_check_health_returns_true(self):
        client = BasicAuthClient(username="admin", password="secret123")
        assert client.check_health() is True

    def test_get_auth_headers(self):
        client = BasicAuthClient(username="admin", password="secret123")
        headers = client.get_auth_headers()
        expected_token = base64.b64encode(b"admin:secret123").decode("utf-8")
        assert headers == {"Authorization": f"Basic {expected_token}"}

    def test_refresh_returns_none(self):
        client = BasicAuthClient(username="admin", password="secret123")
        assert client.refresh() is None


# ============================================================================
# 3. OAuth2Client
# ============================================================================
class TestOAuth2Client:
    @pytest.fixture(autouse=True)
    def mock_lock_for_legacy_tmp_paths(self):
        # Os testes antigos desta classe usam /tmp; o lock real é coberto
        # separadamente em TestOAuth2SharedCache com tmp_path.
        with patch.object(OAuth2Client, "_cache_lock", side_effect=lambda: nullcontext()):
            yield

    def test_init_stores_values(self):
        client = OAuth2Client(
            token_url="https://api.example.com/token",
            client_id="id123",
            client_secret="secret456",
            redirect_uri="http://localhost:8080/callback",
            scope="read write",
            cache_path="/tmp/tokens.json"
        )
        assert client.token_url == "https://api.example.com/token"
        assert client.client_id == "id123"
        assert client.client_secret == "secret456"
        assert client.redirect_uri == "http://localhost:8080/callback"
        assert client.scope == "read write"

    def test_init_empty_client_id_raises(self):
        with pytest.raises(ConfigurationError):
            OAuth2Client(token_url="url", client_id="", client_secret="s", redirect_uri="r")

    def test_init_empty_secret_raises(self):
        with pytest.raises(ConfigurationError):
            OAuth2Client(token_url="url", client_id="id", client_secret="", redirect_uri="r")

    @patch("core.auth.oauth2_client.time")
    @patch("builtins.open", new_callable=mock_open, read_data='{"access_token": "tok123", "expires_at": 9999999999}')
    def test_ensure_access_token_from_cache(self, mock_file, mock_time):
        mock_time.time.return_value = 1000
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s", redirect_uri="r",
            cache_path="/tmp/tokens.json"
        )
        with patch.object(Path, "exists", return_value=True):
            token = client.ensure_access_token()
        assert token == "tok123"

    @patch("core.auth.oauth2_client.time")
    def test_ensure_access_token_no_tokens_raises(self, mock_time):
        mock_time.time.return_value = 1000
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s", redirect_uri="r",
            cache_path="/tmp/tokens.json"
        )
        with patch.object(Path, "exists", return_value=False):
            with pytest.raises(AuthenticationError):
                client.ensure_access_token()

    @patch("core.auth.oauth2_client.time")
    @patch("builtins.open", new_callable=mock_open, read_data='{"access_token": "old", "expires_at": 1000, "refresh_token": "ref123"}')
    def test_ensure_access_token_expired_triggers_refresh(self, mock_file, mock_time):
        mock_time.time.return_value = 9999999999
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s", redirect_uri="r",
            cache_path="/tmp/tokens.json"
        )
        with patch.object(Path, "exists", return_value=True):
            with patch("core.auth.oauth2_client.requests") as mock_requests, patch.object(client, "_save_tokens"):
                mock_resp = Mock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = {"access_token": "new_tok", "expires_in": 3600}
                mock_resp.raise_for_status = Mock()
                mock_requests.post.return_value = mock_resp
                mock_requests.auth.HTTPBasicAuth = Mock()
                token = client.ensure_access_token()
        assert token == "new_tok"

    @patch("core.auth.oauth2_client.requests")
    def test_exchange_code_success(self, mock_requests):
        client = OAuth2Client(
            token_url="https://api.example.com/token",
            client_id="id123", client_secret="sec456",
            redirect_uri="http://localhost:8080/callback",
            cache_path="/tmp/tokens.json"
        )
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"access_token": "atok", "refresh_token": "rtok", "expires_in": 3600}
        mock_resp.raise_for_status = Mock()
        mock_requests.post.return_value = mock_resp
        mock_requests.auth.HTTPBasicAuth = Mock()

        with patch.object(OAuth2Client, "_save_tokens"):
            result = client.exchange_code("auth_code_123")
        assert result["access_token"] == "atok"

    @patch("core.auth.oauth2_client.requests")
    def test_exchange_code_failure_raises(self, mock_requests):
        import requests as real_requests
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        mock_resp = Mock()
        mock_resp.status_code = 400
        mock_resp.text = "Bad Request"
        mock_resp.raise_for_status.side_effect = real_requests.exceptions.HTTPError(response=mock_resp)
        mock_requests.post.return_value = mock_resp
        mock_requests.exceptions.RequestException = real_requests.exceptions.RequestException
        mock_requests.auth.HTTPBasicAuth = Mock()

        with pytest.raises(AuthenticationError):
            client.exchange_code("bad_code")

    @patch("core.auth.oauth2_client.requests")
    def test_refresh_success(self, mock_requests):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"access_token": "refreshed_tok", "expires_in": 3600}
        mock_resp.raise_for_status = Mock()
        mock_requests.post.return_value = mock_resp
        mock_requests.auth.HTTPBasicAuth = Mock()

        with patch.object(OAuth2Client, "_save_tokens"):
            result = client.refresh("ref_token_123")
        assert result["access_token"] == "refreshed_tok"

    def test_refresh_no_token_raises(self):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        with patch.object(Path, "exists", return_value=False):
            with pytest.raises(AuthenticationError):
                client.refresh()

    def test_load_tokens_file_not_exists(self):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        with patch.object(Path, "exists", return_value=False):
            assert client._load_tokens() == {}

    def test_load_tokens_invalid_json(self):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        m = mock_open(read_data="not valid json")
        with patch("builtins.open", m):
            with patch.object(Path, "exists", return_value=True):
                assert client._load_tokens() == {}

    # --- Keepalive ---

    def test_start_keepalive_creates_daemon_thread(self):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        client.start_keepalive()
        assert client._keepalive_thread is not None
        assert client._keepalive_thread.is_alive()
        assert client._keepalive_thread.daemon is True

    def test_start_keepalive_idempotent(self):
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        client.start_keepalive()
        t1 = client._keepalive_thread
        client.start_keepalive()
        t2 = client._keepalive_thread
        assert t1 is t2

    # --- Refresh token invalid flag ---

    @patch("core.auth.oauth2_client.time")
    def test_refresh_token_invalid_flag_blocks_retry(self, mock_time):
        mock_time.time.return_value = 1000
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        client._refresh_token_invalid = True
        m = mock_open(read_data='{"access_token": "old", "expires_at": 100, "refresh_token": "ref123"}')
        with patch("builtins.open", m):
            with patch.object(Path, "exists", return_value=True):
                with pytest.raises(InvalidGrantError, match="invalid_grant"):
                    client.ensure_access_token()

    # --- Retry on transient failure ---

    @patch("core.auth.oauth2_client.time")
    def test_ensure_access_token_retry_on_timeout(self, mock_time):
        mock_time.time.return_value = 9999999999
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        m = mock_open(read_data='{"access_token": "old", "expires_at": 1000, "refresh_token": "ref123"}')
        with patch("builtins.open", m):
            with patch.object(Path, "exists", return_value=True):
                with patch("core.auth.oauth2_client.requests") as mock_requests, patch.object(client, "_save_tokens"):
                    import requests as real_requests
                    # First 2 calls timeout, 3rd succeeds
                    timeout_exc = real_requests.exceptions.Timeout("timeout")
                    mock_resp = Mock()
                    mock_resp.status_code = 200
                    mock_resp.json.return_value = {"access_token": "new_tok", "expires_in": 3600}
                    mock_resp.raise_for_status = Mock()
                    mock_requests.post.side_effect = [timeout_exc, timeout_exc, mock_resp]
                    mock_requests.auth.HTTPBasicAuth = Mock()
                    mock_requests.exceptions.Timeout = real_requests.exceptions.Timeout
                    mock_requests.exceptions.RequestException = real_requests.exceptions.RequestException
                    token = client.ensure_access_token()
        assert token == "new_tok"

    @patch("core.auth.oauth2_client.time")
    def test_ensure_access_token_invalid_grant_sets_flag(self, mock_time):
        mock_time.time.return_value = 9999999999
        client = OAuth2Client(
            token_url="url", client_id="id", client_secret="s",
            redirect_uri="r", cache_path="/tmp/tokens.json"
        )
        m = mock_open(read_data='{"access_token": "old", "expires_at": 1000, "refresh_token": "ref123"}')
        with patch("builtins.open", m):
            with patch.object(Path, "exists", return_value=True):
                with patch("core.auth.oauth2_client.requests") as mock_requests:
                    import requests as real_requests
                    mock_resp = Mock()
                    mock_resp.status_code = 400
                    mock_resp.text = '{"error":"invalid_grant"}'
                    mock_resp.json.return_value = {"error": "invalid_grant"}
                    mock_requests.post.return_value = mock_resp
                    mock_requests.auth.HTTPBasicAuth = Mock()
                    mock_requests.exceptions.RequestException = real_requests.exceptions.RequestException
                    with pytest.raises(InvalidGrantError, match="invalid_grant"):
                        client.ensure_access_token()
        assert client._refresh_token_invalid is True


class TestOAuth2SharedCache:
    """Duas instâncias devem compartilhar o cache sem reutilizar refresh token rotacionado."""

    def test_concurrent_refresh_uses_new_cache(self, tmp_path):
        cache = tmp_path / "tokens.json"
        cache.write_text(json.dumps({"access_token": "old", "refresh_token": "old-refresh", "expires_at": 0}))
        clients = [OAuth2Client("url", "id", "secret", "redirect", cache_path=cache) for _ in range(2)]
        started = threading.Event()
        release = threading.Event()

        def respond(*args, **kwargs):
            started.set()
            assert release.wait(timeout=5)
            response = Mock(status_code=200)
            response.json.return_value = {
                "access_token": "new", "refresh_token": "new-refresh", "expires_in": 3600
            }
            return response

        with patch("core.auth.oauth2_client.requests.post", side_effect=respond) as post:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(clients[0].ensure_access_token)
                assert started.wait(timeout=5)
                second = pool.submit(clients[1].ensure_access_token)
                release.set()
                assert first.result(timeout=10) == "new"
                assert second.result(timeout=10) == "new"

        assert post.call_count == 1
        assert json.loads(cache.read_text())["refresh_token"] == "new-refresh"

    def test_http_400_other_than_invalid_grant_does_not_poison_cache(self, tmp_path):
        cache = tmp_path / "tokens.json"
        cache.write_text(json.dumps({"access_token": "old", "refresh_token": "ref", "expires_at": 0}))
        client = OAuth2Client("url", "id", "secret", "redirect", cache_path=cache)
        response = Mock(status_code=400)
        response.json.return_value = {"error": "temporarily_unavailable"}
        with patch("core.auth.oauth2_client.requests.post", return_value=response):
            with patch("core.auth.oauth2_client.time.sleep"):
                with pytest.raises(AuthenticationError, match="HTTP 400") as exc:
                    client.ensure_access_token()
        assert not isinstance(exc.value, InvalidGrantError)
        assert client._refresh_token_invalid is False

    def test_rotated_refresh_token_is_reused_after_invalid_grant(self, tmp_path):
        cache = tmp_path / "tokens.json"
        cache.write_text(json.dumps({"access_token": "old", "refresh_token": "old-ref", "expires_at": 0}))
        client = OAuth2Client("url", "id", "secret", "redirect", cache_path=cache)

        def concurrent_rotation(_refresh_token):
            cache.write_text(json.dumps({
                "access_token": "new", "refresh_token": "new-ref", "expires_at": 9999999999
            }))
            raise InvalidGrantError("invalid_grant")

        with patch.object(client, "_do_refresh", side_effect=concurrent_rotation):
            assert client.ensure_access_token() == "new"
        assert client._refresh_token_invalid is False

    def test_401_with_token_already_rotated_does_not_refresh_again(self, tmp_path):
        cache = tmp_path / "tokens.json"
        cache.write_text(json.dumps({"access_token": "new", "refresh_token": "new-ref", "expires_at": 9999999999}))
        client = OAuth2Client("url", "id", "secret", "redirect", cache_path=cache)
        with patch("core.auth.oauth2_client.requests.post") as post:
            assert client.refresh_if_stale("old") == "new"
        post.assert_not_called()

    def test_successful_refresh_with_disk_error_is_not_retried(self, tmp_path):
        cache = tmp_path / "tokens.json"
        cache.write_text(json.dumps({"access_token": "old", "refresh_token": "ref", "expires_at": 0}))
        client = OAuth2Client("url", "id", "secret", "redirect", cache_path=cache)
        response = Mock(status_code=200)
        response.json.return_value = {"access_token": "new", "refresh_token": "new-ref", "expires_in": 3600}
        with patch("core.auth.oauth2_client.requests.post", return_value=response) as post:
            with patch("core.auth.oauth2_client.os.replace", side_effect=OSError("disk full")):
                with pytest.raises(TokenPersistenceError, match="salvar cache"):
                    client.ensure_access_token()
        post.assert_called_once()
        assert json.loads(cache.read_text())["refresh_token"] == "ref"


# ============================================================================
# 4. Auth Factory
# ============================================================================
class TestAuthFactory:
    def test_create_none_when_no_config(self):
        assert create_auth_client(None) is None

    def test_create_none_when_empty_dict(self):
        assert create_auth_client({}) is None

    def test_create_none_when_kind_none(self):
        assert create_auth_client({"kind": "none"}) is None

    def test_create_none_when_kind_unknown(self):
        assert create_auth_client({"kind": "weird_thing"}) is None

    @patch.dict("os.environ", {"MY_API_KEY": "abc123def456ghij"})
    def test_create_api_key_client(self):
        config = {"kind": "api_key", "key_env": "MY_API_KEY"}
        client = create_auth_client(config)
        assert isinstance(client, ApiKeyClient)
        assert client.api_key == "abc123def456ghij"

    @patch.dict("os.environ", {"API_USER": "admin", "API_PASS": "secret123"})
    def test_create_basic_auth_client(self):
        config = {"kind": "basic_auth", "username_env": "API_USER", "password_env": "API_PASS"}
        client = create_auth_client(config)
        assert isinstance(client, BasicAuthClient)
        assert client.username == "admin"

    @patch.dict("os.environ", {}, clear=True)
    def test_create_api_key_missing_env_raises(self):
        config = {"kind": "api_key", "key_env": "NONEXISTENT"}
        with pytest.raises(ConfigurationError):
            create_auth_client(config)

    @patch.dict("os.environ", {}, clear=True)
    def test_create_basic_auth_missing_env_raises(self):
        config = {"kind": "basic_auth", "username_env": "NO_USER", "password_env": "NO_PASS"}
        with pytest.raises(ConfigurationError):
            create_auth_client(config)

    @patch.dict("os.environ", {
        "OAUTH_CLIENT_ID": "cid123",
        "OAUTH_CLIENT_SECRET": "csec456",
        "OAUTH_TOKEN_URL": "https://api.example.com/token",
        "OAUTH_REDIRECT_URI": "http://localhost:8080/callback"
    })
    def test_create_oauth2_client(self):
        config = {
            "kind": "oauth2_generic",
            "client_id_env": "OAUTH_CLIENT_ID",
            "client_secret_env": "OAUTH_CLIENT_SECRET",
            "token_url_env": "OAUTH_TOKEN_URL",
            "redirect_uri_env": "OAUTH_REDIRECT_URI"
        }
        with patch("core.auth.factory.Path") as mock_path:
            mock_path.return_value.exists.return_value = False
            mock_path.return_value.__truediv__ = Mock(return_value=Mock(exists=Mock(return_value=False)))
            client = create_auth_client(config)
        assert isinstance(client, OAuth2Client)


# ============================================================================
# 5. validate_auth_config
# ============================================================================
class TestValidateAuthConfig:
    def test_no_config_returns_empty(self):
        assert validate_auth_config("Job1", None) == []

    def test_empty_config_returns_empty(self):
        assert validate_auth_config("Job1", {}) == []

    def test_oauth2_valid_returns_empty(self):
        config = {"kind": "oauth2_generic", "client_id_env": "X"}
        errors = validate_auth_config("Job1", config)
        assert errors == []

    def test_api_key_missing_key_env(self):
        config = {"kind": "api_key"}
        errors = validate_auth_config("Job1", config)
        assert len(errors) == 1
        assert "key_env" in errors[0]

    def test_api_key_invalid_send_as(self):
        config = {"kind": "api_key", "key_env": "K", "send_as": "body"}
        errors = validate_auth_config("Job1", config)
        assert len(errors) == 1
        assert "send_as" in errors[0]

    def test_unknown_kind_returns_error(self):
        config = {"kind": "unknown_type"}
        errors = validate_auth_config("Job1", config)
        assert len(errors) == 1
        assert "unknown_type" in errors[0]

    def test_service_account_missing_credentials_path(self):
        config = {"kind": "service_account"}
        errors = validate_auth_config("Job1", config)
        assert len(errors) == 1
        assert "credentials_path" in errors[0]

    def test_basic_auth_valid_returns_empty(self):
        config = {"kind": "basic_auth", "username_env": "U", "password_env": "P"}
        errors = validate_auth_config("Job1", config)
        assert errors == []

    def test_api_key_valid_returns_empty(self):
        config = {"kind": "api_key", "key_env": "K"}
        errors = validate_auth_config("Job1", config)
        assert errors == []
