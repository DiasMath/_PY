import logging
import logging.handlers
import os
import time
from pathlib import Path
from dotenv import load_dotenv

# --- CONFIGURAÇÃO DE LOG ---
log = logging.getLogger("core.env")

# --- DEFINIÇÃO DA RAIZ ---
# Assume que este arquivo está em: /core/env.py
# .parent = /core
# .parent.parent = / (Raiz do Projeto)
ROOT_DIR = Path(__file__).resolve().parent.parent

def load_global_env():
    """
    Carrega apenas as variáveis globais (da raiz).
    Útil para scripts que não são de um cliente específico (ex: master_nightly).
    """
    global_path = ROOT_DIR / ".env"
    
    if global_path.exists():
        # Carrega sem sobrescrever o que já existe no sistema (prioridade para variáveis de sistema)
        load_dotenv(dotenv_path=global_path)
    else:
        log.warning(f"⚠️  Arquivo .env global não encontrado em: {global_path}")

def load_tenant_env(tenant_id: str) -> bool:
    """
    Carrega o ambiente completo para um cliente:
    1. Carrega o .env Global (Base)
    2. Carrega o .env do Tenant (Sobrescreve/Específico)
    
    Retorna True se o arquivo do cliente foi encontrado e carregado.
    """
    # 1. Garante que as globais (ex: Telegram Token) estejam carregadas
    load_global_env()

    # 2. Busca o arquivo específico do cliente
    tenant_env_path = ROOT_DIR / "tenants" / tenant_id / "config" / ".env"
    
    if not tenant_env_path.exists():
        log.error(f"❌ Configuração (.env) não encontrada para: {tenant_id}")
        return False

    # 3. Carrega o Tenant com override=True
    # Isso garante que se o cliente tiver uma DB_URL ou TELEGRAM_CHAT_ID próprios,
    # eles ganhem prioridade sobre o global.
    load_dotenv(dotenv_path=tenant_env_path, override=True)
    
    return True


def load_tenant_env_sandbox(tenant_id: str) -> tuple:
    """
    Carrega o env do tenant com isolamento completo (sandbox).

    Fluxo:
      1. Salva snapshot de os.environ ANTES de carregar
      2. Chama load_tenant_env() (global + tenant override)
      3. Retorna (cleanup_fn, success) — cleanup restaura o snapshot

    Isso garante que:
      - Variáveis per-tenant (DB_STG_NAME, OAUTH_*, etc.) não vazam entre tenants
      - Variáveis globais são preservadas
      - Funciona para execução sequencial e paralela (ProcessPoolExecutor)

    Uso:
        cleanup, ok = load_tenant_env_sandbox("LOJAJUNTOS")
        if not ok:
            return -1, {"error": "env não encontrado"}, [], []
        try:
            ...  # executa pipeline do tenant
        finally:
            cleanup()  # restaura o estado anterior

    Returns:
        Tupla (cleanup_fn, success_bool).
    """
    # 1. Snapshot do estado atual
    snapshot = os.environ.copy()

    # 2. Carrega env do tenant (pode sobrescrever variáveis)
    success = load_tenant_env(tenant_id)

    # 3. Função de limpeza
    def cleanup():
        os.environ.clear()
        os.environ.update(snapshot)

    return cleanup, success


def setup_tenant_logger(tenant_id: str, log_dir: str = "logs") -> logging.Handler:
    """
    Cria um RotatingFileHandler para o log do tenant.

    O handler é adicionado ao root logger e escrito em logs/{tenant_id}.log.
    Rotação: tamanho máximo LOG_MAX_SIZE_MB (padrão 10MB), backupCount LOG_BACKUP_COUNT (padrão 5).

    Args:
        tenant_id: ID do tenant (ex: "LOJAJUNTOS").
        log_dir: Diretório onde os logs são salvos (padrão: "logs").

    Returns:
        O handler criado (para poder remover depois com removeHandler + close).
    """
    log_path = ROOT_DIR / log_dir / f"{tenant_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    max_bytes = int(os.getenv("LOG_MAX_SIZE_MB", "10")) * 1024 * 1024
    backup_count = int(os.getenv("LOG_BACKUP_COUNT", "5"))

    handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    ))
    handler.setLevel(logging.INFO)

    # Adiciona ao root logger para capturar logs de todos os módulos
    logging.getLogger().addHandler(handler)

    log.info(f"📝 Log do tenant '{tenant_id}' configurado em: {log_path}")
    return handler


def cleanup_old_logs(log_dirs: list = None) -> int:
    """
    Deleta arquivos de log mais antigos que LOG_RETENTION_DAYS.

    Varre os diretórios informados e remove arquivos com
    modified_time superior ao limite de retenção.

    Args:
        log_dirs: Lista de diretórios relativos à raiz do projeto.
                  Padrão: ["logs", "nightly_logs"].

    Returns:
        Quantidade de arquivos deletados.
    """
    if log_dirs is None:
        log_dirs = ["logs", "nightly_logs"]

    retention_days = int(os.getenv("LOG_RETENTION_DAYS", "30"))
    cutoff = time.time() - (retention_days * 86400)
    deleted = 0

    for log_dir in log_dirs:
        dir_path = ROOT_DIR / log_dir
        if not dir_path.exists():
            continue
        for f in dir_path.glob("*.log*"):
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink()
                deleted += 1

    return deleted


def get_tenant_config_dir(tenant_id: str) -> Path:
    """
    Caminho padrão da pasta de configuração do tenant:
    tenants/<TENANT_ID>/config/

    Todo arquivo de configuração do tenant (.env, config.json,
    reporting_kpis.json, etc.) deve morar aqui — mesma pasta, por convenção.
    """
    return ROOT_DIR / "tenants" / tenant_id / "config"


def get_client_output_dir(tenant_id: str, subfolder: str = "Relatórios") -> Path:
    """
    Resolve a pasta de saída dos relatórios/documentos do cliente, fora do
    repositório de código — mesma estrutura para todo cliente, só troca o nome:

        <CLIENTES_BASE_DIR>/<TENANT_ID>/Documentos/<subfolder>

    Ex: CLIENTES_BASE_DIR=D:\\DATAMAT\\CLIENTES e tenant_id="LOJAJUNTOS" gera:
        D:\\DATAMAT\\CLIENTES\\LOJAJUNTOS\\Documentos\\Relatórios

    Para NEXOTECH, é a mesma estrutura, só troca o tenant_id — nenhum código
    muda, só o parâmetro.

    Se CLIENTES_BASE_DIR não estiver configurado (.env global), cai para
    <raiz do projeto>/outputs/<TENANT_ID>/ com um aviso no log — útil para
    rodar local/teste sem precisar da estrutura de pastas de cliente.

    A pasta é criada automaticamente se não existir.
    """
    base = os.getenv("CLIENTES_BASE_DIR")
    if base:
        output_dir = Path(base) / tenant_id / "Documentos" / subfolder
    else:
        log.warning(
            "⚠️  CLIENTES_BASE_DIR não configurado no .env global — "
            f"salvando em outputs/{tenant_id}/ (uso local/teste apenas)."
        )
        output_dir = ROOT_DIR / "outputs" / tenant_id / subfolder

    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir