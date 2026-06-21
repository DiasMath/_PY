#!/usr/bin/env python3
"""
Master Nightly - Orquestrador de Cargas Noturnas (Modo Detalhado)
Gera um relatório extenso com contagem de linhas por tabela.

Suporta execução paralela de tenants via ProcessPoolExecutor.
Cada tenant roda em processo isolado com sandbox de env (zero vazamento).
"""
import sys
import time
import logging
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

# --- SETUP DE CAMINHOS ---
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

# --- IMPORTS ---
from core.main import run_tenant_pipeline
from core.alerts import send_telegram_text
from core.env import load_global_env, cleanup_old_logs

# --- CONFIGURAÇÃO DE LOG ---
log_dir = ROOT_DIR / "nightly_logs"
log_dir.mkdir(exist_ok=True)

root_logger = logging.getLogger()
# Limpa handlers anteriores para evitar duplicidade em re-execuções manuais
if root_logger.handlers:
    for handler in root_logger.handlers:
        root_logger.removeHandler(handler)

nightly_log_file = log_dir / f"nightly_{datetime.now().strftime('%Y%m%d')}.log"
file_handler = logging.FileHandler(nightly_log_file, encoding='utf-8')
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

# Adiciona console handler também para ver rodando
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(logging.Formatter('%(message)s'))

root_logger.addHandler(file_handler)
root_logger.addHandler(console_handler)

log = logging.getLogger("MasterNightly")


def _process_tenant(tenant_id: str) -> dict:
    """
    Executa o pipeline de um tenant. Roda em processo separado (ProcessPoolExecutor).

    Cada processo tem seu próprio os.environ (isolado pelo spawn do Windows/Linux).
    O sandbox dentro de run_tenant_pipeline garante que variáveis per-tenant
    são limpas antes de retornar.

    Antes de rodar o pipeline, executa TenantValidator para pré-validar
    o tenant (config, auth, DB, API). Se falhar, o tenant é pulado.

    Returns:
        Dict com resultado do tenant: {tenant_id, rows, details, proc_names, failed_jobs, error, duration, status}
        status pode ser: "OK", "SKIP", "ERROR"
    """
    tenant_start = time.time()
    try:
        # --- Pré-validação automática ---
        from core.validate import TenantValidator
        validator = TenantValidator(tenant_id)
        val_results = validator.run_all()

        # Verifica se algum check não-pulado falhou
        failed_checks = [r for r in val_results if not r.passed and not r.skipped]
        if failed_checks:
            duration = time.time() - tenant_start
            failed_names = [f"{r.name}: {r.detail}" for r in failed_checks]
            log.warning(f"⚠️ Validate falhou para {tenant_id}: {'; '.join(failed_names)}")
            return {
                "tenant_id": tenant_id,
                "rows": 0,
                "details": {},
                "proc_names": [],
                "failed_jobs": [],
                "error": f"Validate falhou: {'; '.join(failed_names)}",
                "duration": duration,
                "status": "SKIP",
            }

        # --- Execução do pipeline ---
        rows, details, proc_names, failed_jobs = run_tenant_pipeline(tenant_id)
        duration = time.time() - tenant_start
        return {
            "tenant_id": tenant_id,
            "rows": rows,
            "details": details,
            "proc_names": proc_names,
            "failed_jobs": failed_jobs,
            "error": None,
            "duration": duration,
            "status": "OK",
        }
    except Exception as e:
        duration = time.time() - tenant_start
        return {
            "tenant_id": tenant_id,
            "rows": -1,
            "details": {},
            "proc_names": [],
            "failed_jobs": [],
            "error": str(e),
            "duration": duration,
            "status": "ERROR",
        }


def get_target_tenants() -> list:
    load_global_env()
    nightly_var = os.getenv("NIGHTLY_CLIENTS", "").strip()
    valid_tenants = []
    
    if nightly_var:
        log.info(f"📋 Modo Manual (NIGHTLY_CLIENTS): {nightly_var}")
        requested_tenants = [t.strip() for t in nightly_var.split(',') if t.strip()]
        for t in requested_tenants:
            tenant_path = ROOT_DIR / "tenants" / t
            if tenant_path.exists() and (tenant_path / "config" / ".env").exists():
                valid_tenants.append(t)
            else:
                log.warning(f"⚠️  Tenant '{t}' ignorado (pasta ou .env ausente).")
    else:
        log.info("🔍 NIGHTLY_CLIENTS vazio. Escaneando tenants...")
        tenants_dir = ROOT_DIR / "tenants"
        if tenants_dir.exists():
            for item in tenants_dir.iterdir():
                if item.is_dir() and not item.name.startswith("_"):
                    if (item / "config" / ".env").exists():
                        valid_tenants.append(item.name)
    return sorted(valid_tenants)


def format_duration(seconds):
    return str(timedelta(seconds=int(seconds)))


def run_nightly_batch():
    start_time = time.time()
    batch_date = datetime.now().strftime("%d/%m/%Y")
    
    log.info(f"🚀 INICIANDO BATERIA NOTURNA DETALHADA - {batch_date}")
    
    # Limpa logs antigos antes de começar
    deleted = cleanup_old_logs()
    if deleted:
        log.info(f"🧹 {deleted} log(s) antigo(s) removido(s)")
    
    tenants = get_target_tenants()
    if not tenants:
        log.warning("⛔ Nenhum tenant para rodar.")
        return

    # Max workers configurável via .env (padrão: 2)
    load_global_env()
    max_workers = int(os.getenv("NIGHTLY_MAX_WORKERS", "2"))
    # Não usar mais workers que tenants
    max_workers = min(max_workers, len(tenants))

    log.info(f"⚡ Paralelismo: {max_workers} processo(s) para {len(tenants)} tenant(s)")

    # --- EXECUÇÃO PARALELA ---
    results = []
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        # Submete todos os tenants ao pool
        future_to_tenant = {
            executor.submit(_process_tenant, tenant_id): tenant_id
            for tenant_id in tenants
        }

        # Coleta resultados conforme completam
        for future in as_completed(future_to_tenant):
            tenant_id = future_to_tenant[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                log.critical(f"💥 Crash ao coletar resultado de {tenant_id}: {e}")
                results.append({
                    "tenant_id": tenant_id,
                    "rows": -1,
                    "details": {},
                    "proc_names": [],
                    "failed_jobs": [],
                    "error": str(e),
                    "duration": 0,
                })

    # --- MONTAGEM DO RELATÓRIO ---
    global_stats = {"success": 0, "failure": 0, "skipped": 0, "total_rows": 0}
    report_blocks = []

    # Ordena resultados pela ordem original dos tenants
    results_by_order = sorted(results, key=lambda r: tenants.index(r["tenant_id"]))

    for r in results_by_order:
        tenant_id = r["tenant_id"]
        duration = format_duration(r["duration"])
        status = r.get("status", "OK")

        if status == "SKIP":
            # --- CASO DE SKIP (validate falhou) ---
            global_stats["skipped"] += 1
            error_msg = r["error"] or "Validate falhou"
            log.warning(f"⏭️ Pulado {tenant_id}: {error_msg}")
            
            block = (
                f"⏭️ *{tenant_id}* (Pulado)\n"
                f"⏱️ `{duration}`\n"
                f"⚠️ _{error_msg}_"
            )
            report_blocks.append(block)

        elif r["rows"] == -1:
            # --- CASO DE ERRO ---
            global_stats["failure"] += 1
            error_msg = r["error"] or "Erro desconhecido"
            log.error(f"❌ Falha em {tenant_id}: {error_msg}")
            
            block = (
                f"❌ *{tenant_id}* (Falha)\n"
                f"⏱️ `{duration}`\n"
                f"💀 _Erro: {error_msg}_"
            )
            report_blocks.append(block)

        else:
            # --- CASO DE SUCESSO ---
            global_stats["success"] += 1
            global_stats["total_rows"] += r["rows"]
            log.info(f"✅ Sucesso em {tenant_id}: {r['rows']} linhas")

            details = r["details"]
            proc_names = r["proc_names"]
            failed_jobs = r["failed_jobs"]

            # 1. TRATAMENTO DOS JOBS (STAGING)
            total_ins = 0
            total_upd = 0
            jobs_str = ""

            sorted_jobs = sorted(details, key=lambda x: x[1] + x[2], reverse=True)

            for job_name, ins, upd in sorted_jobs:
                total_ins += ins
                total_upd += upd
                if ins > 0 or upd > 0:
                    jobs_str += f"   ├─ `{job_name}`: 🟢+{ins} | 🔵~{upd}\n"
            
            if not jobs_str:
                jobs_str = "   (Sem novos dados)\n"

            # 2. TRATAMENTO DAS PROCEDURES (DW)
            procs_str = ""
            if proc_names:
                for proc in proc_names:
                    procs_str += f"   ⚙️ `{proc}`\n"
            else:
                procs_str = "   ⚠️ _Nenhuma procedure executada_\n"
            
            # 3. TRATAMENTO DOS JOBS COM FALHA/ROLLBACK
            failed_str = ""
            if failed_jobs:
                for f in failed_jobs:
                    failed_str += f"   ├─ `{f['job']}`: ❌ {f['error']}\n"
            else:
                failed_str = "   (Nenhum)\n"
                
            # === MONTAGEM DO BLOCO ===
            block = (
                f"✅ *{tenant_id}*\n"
                f"⏱️ Duração: `{duration}`\n"
                f"📂 *Carga Staging:*\n"
                f"{jobs_str}"
                f"   ━━━━━━━━━━━━━━━━\n"
                f"   ∑ *Total Staging*: 🟢+{total_ins} | 🔵~{total_upd}"
                f"\n\n🔄 *Jobs com Falha/Rollback:*\n"
                f"{failed_str}"
                f"\n🏗️ *Procedures (DW):*\n"
                f"{procs_str}"
            )
            report_blocks.append(block)

    # --- MONTAGEM DA MENSAGEM FINAL ---
    total_duration = format_duration(time.time() - start_time)
    header_icon = "⚠️" if global_stats["failure"] > 0 else "📊"
    
    skipped_str = f" | ⏭️ Pulados: {global_stats['skipped']}" if global_stats["skipped"] > 0 else ""
    
    final_msg = (
        f"{header_icon} *RELATÓRIO DE CARGA: {batch_date}*\n"
        f"⏱️ Tempo Total: {total_duration}\n"
        f"🏁 Sucessos: {global_stats['success']} | ❌ Falhas: {global_stats['failure']}{skipped_str}\n"
        f"📉 Linhas Totais: {global_stats['total_rows']}\n\n"
        f"━━━━━━━━━━━━━━━━\n"
    )

    final_msg += "\n\n".join(report_blocks)

    log.info("Enviando relatório detalhado para o Telegram...")
    log.info(final_msg) 
    
    send_telegram_text(final_msg, parse_mode="Markdown")
    
    log.info("💤 Bateria Noturna Finalizada.")


if __name__ == "__main__":
    run_nightly_batch()
