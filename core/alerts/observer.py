from __future__ import annotations
from datetime import datetime
from typing import Dict, Any
from .telegram import TelegramAlert

class PipelineObserver:
    """
    Centraliza a lógica de notificação do DataMat. 
    Lida com eventos de ETL (Pipelines) e eventos de Infraestrutura (Sistema)
    usando exclusivamente o Telegram.
    """
    def __init__(self):
        # Instancia o 'carteiro' do Telegram uma única vez
        self.telegram = TelegramAlert()

    def notify_failure(self, tenant: str, job_name: str, error: Exception, tb: str = None):
        """Notifica falha de pipeline via Telegram (sem traceback detalhado)."""
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        error_type = error.__class__.__name__

        if error.__cause__:
            short_msg = str(error.__cause__)[:50]
        elif str(error):
            short_msg = str(error)[:50]
        else:
            short_msg = error_type

        tg_msg = (
            f"🚨 *FALHA: {tenant}*\n"
            f"*Job:* `{job_name}`\n"
            f"*Erro:* `{error_type}` - {short_msg}\n"
            f"🕒 {timestamp}"
        )

        self.telegram.send(tg_msg, parse_mode="Markdown")

    def notify_success(self, tenant: str, stats: Dict[str, Any]):
        """Notifica sucesso do ETL."""
        msg = f"✅ *{tenant}*: Pipeline concluído com sucesso.\n"
        for k, v in stats.items():
            msg += f"- {k}: {v}\n"
        
        self.telegram.send(msg, parse_mode="Markdown")

    def notify_system_event(self, subject: str, message: str, is_error: bool = False, parse_mode: str = "HTML"):
        """
        Notifica eventos de infraestrutura via Telegram, incorporando o Assunto (subject).
        """
        # Formata o cabeçalho usando o Subject
        icone = "🚨" if is_error else "ℹ️"
        
        if parse_mode == "HTML":
            full_message = f"{icone} <b>{subject}</b>\n\n{message}"
        elif parse_mode == "Markdown":
            full_message = f"{icone} *{subject}*\n\n{message}"
        else:
            full_message = f"{icone} {subject}\n\n{message}"

        # Envia a mensagem completa
        return self.telegram.send(full_message, parse_mode=parse_mode)

# Instância Singleton para uso fácil no projeto inteiro
observer = PipelineObserver()
