"""
test_alerts_unit.py — Testes unitários para os módulos de alerts.

Cobre: telegram (_split_message, TelegramAlert.send, _send_single_chunk),
       email (send_email, _get_env), observer (PipelineObserver).
"""
import os
import pytest
from unittest.mock import Mock, patch, MagicMock

from core.alerts.telegram import _split_message, TelegramAlert, send_telegram_text
from core.alerts.email import send_email, _get_env
from core.alerts.observer import PipelineObserver


# ============================================================================
# 1. _split_message — Telegram
# ============================================================================
class TestSplitMessage:
    """Testes da função pura _split_message()."""

    def test_short_message_single_chunk(self):
        """Mensagem curta → retorna lista com 1 chunk."""
        msg = "Hello World"
        result = _split_message(msg)
        assert result == [msg]

    def test_long_message_splits_on_newline(self):
        """Mensagem longa com quebras → corte na quebra de linha."""
        msg = "line1\n" + "x" * 4000 + "\nline2"
        result = _split_message(msg)
        assert len(result) >= 2
        # Primeiro chunk termina em quebra de linha
        assert not result[0].endswith("x")

    def test_long_message_without_newlines_splits_on_space(self):
        """Mensagem longa sem quebras → corte no espaço."""
        msg = "word " * 1000  # ~5000 chars
        result = _split_message(msg)
        assert len(result) >= 2

    def test_very_long_message_multiple_chunks(self):
        """Mensagem > 8000 chars → múltiplos chunks."""
        msg = "A" * 10000
        result = _split_message(msg)
        assert len(result) >= 3
        for chunk in result:
            assert len(chunk) <= 4000


# ============================================================================
# 2. TelegramAlert — send / _send_single_chunk
# ============================================================================
class TestTelegramAlert:
    """Testes da classe TelegramAlert."""

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""})
    def test_missing_credentials_returns_false(self):
        """Sem credenciais → retorna False."""
        alert = TelegramAlert()
        result = alert.send("test message")
        assert result is False

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "token123", "TELEGRAM_CHAT_ID": "chat456"})
    @patch("core.alerts.telegram.requests.post")
    def test_send_single_chunk_success(self, mock_post):
        """_send_single_chunk com sucesso → retorna True."""
        mock_post.return_value = Mock(ok=True)
        alert = TelegramAlert()

        result = alert._send_single_chunk("test", None, True)

        assert result is True
        mock_post.assert_called_once()

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "token123", "TELEGRAM_CHAT_ID": "chat456"})
    @patch("core.alerts.telegram.requests.post")
    @patch("core.alerts.telegram.time.sleep")
    def test_send_single_chunk_429_retries(self, mock_sleep, mock_post):
        """_send_single_chunk com 429 → retry com backoff."""
        mock_response_429 = Mock(ok=False, status_code=429, headers={"Retry-After": "1"})
        mock_response_ok = Mock(ok=True)
        mock_post.side_effect = [mock_response_429, mock_response_ok]

        alert = TelegramAlert()
        result = alert._send_single_chunk("test", None, True)

        assert result is True
        assert mock_post.call_count == 2

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "token123", "TELEGRAM_CHAT_ID": "chat456"})
    @patch("core.alerts.telegram.requests.post")
    def test_send_with_credentials_succeeds(self, mock_post):
        """send() com credenciais + mock → retorna True."""
        mock_post.return_value = Mock(ok=True)
        alert = TelegramAlert()

        result = alert.send("Hello Telegram")

        assert result is True

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "token123", "TELEGRAM_CHAT_ID": "chat456"})
    @patch("core.alerts.telegram.requests.post")
    @patch("core.alerts.telegram._split_message")
    def test_send_splits_long_message(self, mock_split, mock_post):
        """send() com mensagem longa → fatia e envia pedaços."""
        mock_split.return_value = ["chunk1", "chunk2"]
        mock_post.return_value = Mock(ok=True)
        alert = TelegramAlert()

        result = alert.send("long message")

        assert result is True
        assert mock_post.call_count == 2


# ============================================================================
# 3. send_telegram_text — Legacy wrapper
# ============================================================================
class TestSendTelegramText:
    """Testes da função legacy send_telegram_text()."""

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "token", "TELEGRAM_CHAT_ID": "chat"})
    @patch("core.alerts.telegram.requests.post")
    def test_legacy_function_works(self, mock_post):
        """send_telegram_text instancia TelegramAlert internamente."""
        mock_post.return_value = Mock(ok=True)
        result = send_telegram_text("legacy test")
        assert result is True


# ============================================================================
# 4. _get_env — Email
# ============================================================================
class TestGetEnv:
    """Testes da função _get_env()."""

    @patch.dict(os.environ, {
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user@test.com",
        "SMTP_PASS": "secret",
        "SMTP_FROM": "from@test.com",
        "SMTP_TO": "to1@test.com,to2@test.com",
        "SMTP_TLS": "1"
    })
    def test_returns_correct_dict(self):
        """Retorna dict com todas as chaves SMTP."""
        cfg = _get_env()
        assert cfg["host"] == "smtp.example.com"
        assert cfg["port"] == 587
        assert cfg["user"] == "user@test.com"
        assert cfg["password"] == "secret"
        assert cfg["from_addr"] == "from@test.com"
        assert cfg["to_addrs"] == ["to1@test.com", "to2@test.com"]
        assert cfg["use_tls"] is True

    @patch.dict(os.environ, {"SMTP_PORT": "465", "SMTP_TLS": "0"})
    def test_tls_disabled(self):
        """SMTP_TLS=0 → use_tls=False."""
        cfg = _get_env()
        assert cfg["use_tls"] is False
        assert cfg["port"] == 465

    @patch.dict(os.environ, {"SMTP_FROM": "", "SMTP_USER": "fallback@test.com"})
    def test_from_addr_fallback_to_user(self):
        """SMTP_FROM vazio → fallback para SMTP_USER."""
        cfg = _get_env()
        assert cfg["from_addr"] == "fallback@test.com"


# ============================================================================
# 5. send_email
# ============================================================================
class TestSendEmail:
    """Testes da função send_email()."""

    @patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_TO": ""})
    def test_missing_config_returns_false(self):
        """SMTP não configurado → retorna False."""
        result = send_email("Subject", "Body")
        assert result is False

    @patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASS": "pass",
        "SMTP_TO": "to@test.com",
        "SMTP_TLS": "1"
    })
    @patch("core.alerts.email.smtplib.SMTP")
    def test_send_success(self, mock_smtp_cls):
        """Envio bem-sucedido → retorna True."""
        mock_server = Mock()
        mock_smtp_cls.return_value.__enter__ = Mock(return_value=mock_server)
        mock_smtp_cls.return_value.__exit__ = Mock(return_value=False)

        result = send_email("Test Subject", "Test Body")

        assert result is True

    @patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_TO": "to@test.com",
        "SMTP_TLS": "1"
    })
    @patch("core.alerts.email.smtplib.SMTP")
    def test_send_smtp_error_returns_false(self, mock_smtp_cls):
        """Erro SMTP → retorna False (não levanta exceção)."""
        mock_smtp_cls.return_value.__enter__ = Mock(side_effect=Exception("Connection refused"))
        mock_smtp_cls.return_value.__exit__ = Mock(return_value=False)

        result = send_email("Subject", "Body")

        assert result is False

    @patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASS": "pass",
        "SMTP_TO": "to@test.com",
        "SMTP_TLS": "1"
    })
    @patch("core.alerts.email.smtplib.SMTP")
    def test_send_with_html_body(self, mock_smtp_cls):
        """Body HTML é anexado corretamente."""
        mock_server = Mock()
        mock_smtp_cls.return_value.__enter__ = Mock(return_value=mock_server)
        mock_smtp_cls.return_value.__exit__ = Mock(return_value=False)

        result = send_email("Subject", "Plain text", body_html="<h1>HTML</h1>")

        assert result is True


# ============================================================================
# 6. PipelineObserver
# ============================================================================
class TestPipelineObserver:
    """Testes da classe PipelineObserver."""

    @patch("core.alerts.observer.TelegramAlert")
    def test_notify_failure_sends_message(self, mock_tg_cls):
        """notify_failure formata e envia mensagem via Telegram."""
        mock_tg = Mock()
        mock_tg_cls.return_value = mock_tg
        observer = PipelineObserver()

        error = Exception("DB connection failed")
        error.__cause__ = None
        observer.notify_failure("TENANT", "JobName", error)

        mock_tg.send.assert_called_once()
        call_args = mock_tg.send.call_args
        assert "FALHA" in call_args[0][0]
        assert "TENANT" in call_args[0][0]
        assert "JobName" in call_args[0][0]

    @patch("core.alerts.observer.TelegramAlert")
    def test_notify_success_sends_message(self, mock_tg_cls):
        """notify_success formata e envia mensagem."""
        mock_tg = Mock()
        mock_tg_cls.return_value = mock_tg
        observer = PipelineObserver()

        stats = {"rows": 100, "jobs": 5}
        observer.notify_success("TENANT", stats)

        mock_tg.send.assert_called_once()
        call_args = mock_tg.send.call_args
        assert "TENANT" in call_args[0][0]

    @patch("core.alerts.observer.TelegramAlert")
    def test_notify_system_event_html_mode(self, mock_tg_cls):
        """notify_system_event com parse_mode='HTML' usa <b> tag."""
        mock_tg = Mock()
        mock_tg_cls.return_value = mock_tg
        observer = PipelineObserver()

        result = observer.notify_system_event("Subject", "Body", is_error=False, parse_mode="HTML")

        mock_tg.send.assert_called_once()
        call_args = mock_tg.send.call_args
        assert "<b>Subject</b>" in call_args[0][0]
        assert "Body" in call_args[0][0]
