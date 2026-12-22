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
import json
import re
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

# --- SETUP DE CAMINHOS ---
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

# --- IMPORTS ---
from core.main import run_tenant_pipeline, get_db_engine
from core.alerts import send_telegram_text
from core.env import load_global_env, cleanup_old_logs
from core.execution_logger import ExecutionLogger
from core.powerbi.secret_monitor import check_pbi_secret_expiry
from core.powerbi.refresh import PowerBIRefreshError, refresh_after_successful_load
from core.errors.exceptions import InvalidGrantError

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
        Dict com resultado do tenant: {tenant_id, rows, details, proc_names, failed_jobs, error, duration, status, gateway_status}
        status pode ser: "OK", "SKIP", "ERROR"
    """
    tenant_start = time.time()
    engine = None
    execution_id = None
    execution_logger = None
    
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
            invalid_grant = any(
                r.name == "auth_health" and getattr(r, "error_code", None) == "invalid_grant"
                for r in failed_checks
            )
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
                "gateway_status": "NOT_CHECKED",
                "error_code": "invalid_grant" if invalid_grant else None,
            }

        # --- Inicializa ExecutionLogger ---
        try:
            engine = get_db_engine()
            execution_logger = ExecutionLogger(engine)
            execution_id = execution_logger.start_execution(tenant_id, "AUTOMATICA")
        except Exception as e:
            log.warning(f"⚠️ Não foi possível inicializar ExecutionLogger para {tenant_id}: {e}")

        # --- Lê config do tenant para Power BI ---
        powerbi_config = None
        workspace_id = os.getenv("PBI_WORKSPACE_ID")
        dataset_id = os.getenv("PBI_DATASET_ID")
        if workspace_id and dataset_id:
            powerbi_config = {"workspace_id": workspace_id, "dataset_id": dataset_id}
            log.info(f"📊 Configuração Power BI encontrada para {tenant_id}")

        # --- Execução do pipeline ---
        rows, details, proc_names, failed_jobs = run_tenant_pipeline(tenant_id)
        duration = time.time() - tenant_start
        pipeline_error = details.get("error") if isinstance(details, dict) else None
        error_code = details.get("error_code") if isinstance(details, dict) else None
        if any(isinstance(job, dict) and job.get("error_code") == "invalid_grant"
               for job in failed_jobs or []):
            error_code = "invalid_grant"
        
        # --- Calcula métricas ---
        qtd_jobs_executados = len(details) if isinstance(details, (list, tuple)) else 0
        qtd_jobs_sucesso = sum(1 for item in details if isinstance(item, (list, tuple)) and len(item) >= 2 and (item[1] >= 0 or item[2] >= 0)) if isinstance(details, (list, tuple)) else 0
        qtd_jobs_falha = len(failed_jobs) if failed_jobs else 0
        qtd_procs = len(proc_names) if proc_names else 0
        
        # Determina status baseado nas métricas
        if rows == -1 or error_code == "invalid_grant":
            pipeline_status = "ERROR"
        elif qtd_jobs_falha > 0:
            pipeline_status = "PARTIAL"
        else:
            pipeline_status = "OK"
        
        # --- Finaliza log de execução ---
        gateway_status = "NOT_CHECKED"
        refresh_error = None
        log_finished = False
        if execution_logger and execution_id:
            try:
                metrics = {
                    "qtd_jobs_executados": qtd_jobs_executados,
                    "qtd_jobs_sucesso": qtd_jobs_sucesso,
                    "qtd_jobs_falha": qtd_jobs_falha,
                    "qtd_procedures_executadas": qtd_procs,
                    "mensagem": None if pipeline_status == "OK" else str(failed_jobs[0]["error"]) if failed_jobs else None,
                }
                execution_logger.finish_execution(execution_id, pipeline_status, metrics)
                execution_logger.update_gateway_status(execution_id, "NOT_CHECKED")
                log_finished = True
            except Exception as e:
                log.warning(f"⚠️ Erro ao finalizar ExecutionLogger para {tenant_id}: {e}")

        # O refresh por API só começa após STG e DW terminarem sem falhas.
        if pipeline_status == "OK":
            if log_finished:
                try:
                    refresh_after_successful_load(
                        execution_logger, execution_id,
                        reserve_future_slots=0,
                        require_schedule_disabled=True,
                    )
                    gateway_status = "OK"
                except PowerBIRefreshError as exc:
                    gateway_status = exc.gateway_status
                    refresh_error = str(exc)
                    log.error("Refresh Power BI não concluído para %s: %s", tenant_id, exc)
                except Exception as exc:
                    gateway_status = "API_ERROR"
                    refresh_error = str(exc)
                    log.exception("Erro inesperado no refresh Power BI de %s", tenant_id)
            else:
                refresh_error = "Log da execução indisponível; refresh não solicitado"
                log.error("%s: %s", tenant_id, refresh_error)

        duration = time.time() - tenant_start
        
        return {
            "tenant_id": tenant_id,
            "rows": rows,
            "details": details,
            "proc_names": proc_names,
            "failed_jobs": failed_jobs,
            "error": pipeline_error or ("Refresh token rejeitado (invalid_grant)" if error_code else None),
            "error_code": error_code,
            "duration": duration,
            "status": pipeline_status,
            "gateway_status": gateway_status,
            "refresh_error": refresh_error,
        }
    except Exception as e:
        duration = time.time() - tenant_start
        
        # Tenta finalizar log mesmo em caso de erro
        if execution_logger and execution_id:
            try:
                execution_logger.finish_execution(execution_id, "ERROR", {"mensagem": str(e)})
            except Exception:
                pass
        
        return {
            "tenant_id": tenant_id,
            "rows": -1,
            "details": {},
            "proc_names": [],
            "failed_jobs": [],
            "error": str(e),
            "error_code": "invalid_grant" if isinstance(e, InvalidGrantError) else None,
            "duration": duration,
            "status": "ERROR",
            "gateway_status": "NOT_CHECKED",
        }
    finally:
        if engine is not None:
            engine.dispose()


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


def _format_gateway_status(status: str) -> str:
    """
    Formata o status do gateway para exibição no relatório.
    
    Args:
        status: Status do gateway ('OK', 'FAILED', 'NOT_CHECKED', etc.)
        
    Returns:
        String formatada com emoji.
    """
    status_map = {
        "OK": "✅ OK",
        "FAILED": "❌ Falhou",
        "PENDING": "⏳ Aguardando",
        "NOT_CHECKED": "⏭️ Não verificado",
        "NOT_CONFIGURED": "⚙️ Não configurado",
        "API_ERROR": "⚠️ Erro na API",
        "NO_REFRESH_HISTORY": "📭 Sem histórico",
        "NO_REFRESH_TODAY": "📭 Sem refresh hoje",
        "MODEL_SYNC_FAILED": "⚠️ Dados atualizados; status não sincronizado no modelo",
    }
    return status_map.get(status, f"❓ {status}")


def _find_execution_id(engine, tenant_id: str) -> int:
    """
    Busca o IdLogExecucao mais recente para o tenant na data de hoje.
    
    Args:
        engine: Engine SQLAlchemy.
        tenant_id: Identificador do tenant.
        
    Returns:
        ID do registro, ou None se não encontrar.
    """
    from sqlalchemy import text
    table = os.getenv("ETL_EXECUTION_LOG_TABLE", "tbInfra_LogCargaExecucao")
    today = datetime.now().strftime("%Y-%m-%d")
    
    sql = text(f"""
        SELECT IdLogExecucao FROM {table}
        WHERE IdCliente = :tenant 
          AND DATE(DataInicio) = :today
        ORDER BY IdLogExecucao DESC
        LIMIT 1
    """)
    
    with engine.connect() as conn:
        result = conn.execute(sql, {"tenant": tenant_id, "today": today})
        row = result.fetchone()
        return row[0] if row else None


def _recheck_gateways(results: list) -> list:
    """
    Re-verifica gateway para todos os tenants e atualiza execution log.
    
    Chamado após sleep até 22:30 para obter o status correto do refresh.
    
    Args:
        results: Lista de dicts com resultados dos tenants.
                 Cada dict deve ter 'tenant_id' e 'gateway_status'.
        
    Returns:
        Lista de results com gateway_status atualizado.
    """
    load_global_env()
    
    for r in results:
        tenant_id = r["tenant_id"]
        
        # Carrega .env do tenant para ter DB_DW_NAME e PBI_WORKSPACE_ID/PBI_DATASET_ID
        tenant_env = ROOT_DIR / "tenants" / tenant_id / "config" / ".env"
        if tenant_env.exists():
            load_dotenv(tenant_env, override=True)
        
        # Cria engine com o DB_DW_NAME do tenant
        engine = get_db_engine()
        logger = ExecutionLogger(engine)
        
        # Lê config do tenant do .env
        powerbi_config = None
        workspace_id = os.getenv("PBI_WORKSPACE_ID")
        dataset_id = os.getenv("PBI_DATASET_ID")
        if workspace_id and dataset_id:
            powerbi_config = {"workspace_id": workspace_id, "dataset_id": dataset_id}
        
        # Re-verifica gateway
        try:
            gateway_status = logger.check_gateway_status(powerbi_config)
            r["gateway_status"] = gateway_status
            log.info(f"🔌 Gateway {tenant_id}: {gateway_status}")
            
            # O gateway é monitorado mesmo quando o ETL foi pulado, mas nesse
            # caso não existe execução da carga para atualizar no banco.
            if r.get("status") != "SKIP":
                exec_id = _find_execution_id(engine, tenant_id)
                if exec_id:
                    logger.update_gateway_status(exec_id, gateway_status)
                    log.info(f"📝 Execution log atualizado: IdLogExecucao={exec_id}")
                else:
                    log.warning(f"⚠️ Execution log não encontrado para {tenant_id}")
        except Exception as e:
            log.warning(f"⚠️ Erro ao re-verificar gateway para {tenant_id}: {e}")
            r["gateway_status"] = "API_ERROR"
    
    return results


def _wait_until_2230():
    """
    Dorme até 22:30 do dia atual.
    
    Se já passou das 22:30, retorna imediatamente.
    """
    now = datetime.now()
    target = now.replace(hour=22, minute=30, second=0, microsecond=0)
    
    if now < target:
        sleep_seconds = (target - now).total_seconds()
        hours = sleep_seconds / 3600
        log.info(f"⏳ Aguardando até 22:30 para verificar gateway... ({hours:.1f}h)")
        time.sleep(sleep_seconds)
    else:
        log.info("⏰ Já passou das 22:30, verificando gateway imediatamente.")


def _send_invalid_grant_alert(tenant_id: str, status: str) -> None:
    """Avisa o operador sem incluir a resposta OAuth ou dados do token."""
    safe_tenant = re.sub(r"[^A-Za-z0-9_-]", "_", tenant_id)
    effect = "Carga pulada" if status == "SKIP" else "Carga interrompida"
    message = (
        "🚨 OAuth2: reautorização necessária\n"
        f"Tenant: {safe_tenant}\n"
        f"Horário: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n"
        f"{effect}: refresh token rejeitado (invalid_grant).\n"
        f"Reautorizar: python scripts/oauth2_setup.py {safe_tenant}\n"
        f"Validar: python -m core.tests.run_tests {safe_tenant} --test complete"
    )
    try:
        sent = send_telegram_text(message, parse_mode=None)
        if sent:
            log.info("Alerta invalid_grant enviado para %s", safe_tenant)
        else:
            log.warning("Falha no envio do alerta invalid_grant para %s", safe_tenant)
    except Exception:
        log.exception("Falha no envio do alerta invalid_grant para %s", safe_tenant)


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
    alerted_tenants = set()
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
                    "status": "ERROR",
                    "error_code": "invalid_grant" if isinstance(e, InvalidGrantError) else None,
                })

            latest = results[-1]
            if latest.get("error_code") == "invalid_grant" and tenant_id not in alerted_tenants:
                alerted_tenants.add(tenant_id)
                _send_invalid_grant_alert(tenant_id, latest.get("status", "ERROR"))

    # --- MONTAGEM DO RELATÓRIO ---
    global_stats = {"success": 0, "failure": 0, "refresh_failure": 0, "skipped": 0, "total_rows": 0}
    report_blocks = []

    # Verifica uma vez o segredo global, sem repetir consulta por tenant.
    secret_status, secret_notice = check_pbi_secret_expiry()
    if secret_status in ("EXPIRING", "EXPIRED"):
        log.warning(secret_notice)
        send_telegram_text(secret_notice, parse_mode=None)
    elif secret_status == "ERROR":
        log.warning(secret_notice)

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
            if r.get("error_code") == "invalid_grant":
                block += "\n🚨 *Ação pendente:* reautorizar OAuth2"
            report_blocks.append(block)

        elif status in ("ERROR", "PARTIAL") or r["rows"] == -1:
            # --- CASO DE ERRO ---
            global_stats["failure"] += 1
            error_msg = r["error"] or ("Carga parcial; Power BI não atualizado" if status == "PARTIAL" else "Erro desconhecido")
            gateway_status = r.get("gateway_status", "NOT_CHECKED")
            log.error(f"❌ Falha em {tenant_id}: {error_msg}")
            
            # Formata status do gateway
            gateway_str = _format_gateway_status(gateway_status)
            
            block = (
                f"❌ *{tenant_id}* (Falha)\n"
                f"⏱️ `{duration}`\n"
                f"💀 _Erro: {error_msg}_\n\n"
                f"🔌 *Gateway Power BI:* {gateway_str}"
            )
            if r.get("error_code") == "invalid_grant":
                block += "\n🚨 *Ação pendente:* reautorizar OAuth2"
            report_blocks.append(block)

        else:
            # --- CASO DE SUCESSO ---
            global_stats["success"] += 1
            global_stats["total_rows"] += r["rows"]
            gateway_status = r.get("gateway_status", "NOT_CHECKED")
            if r.get("refresh_error"):
                global_stats["refresh_failure"] += 1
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
            
            # 4. STATUS DO GATEWAY
            gateway_str = _format_gateway_status(gateway_status)
                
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
                f"\n🔌 *Gateway Power BI:* {gateway_str}"
            )
            if r.get("refresh_error"):
                block += f"\n⚠️ *Refresh não confirmado:* {r['refresh_error']}"
            report_blocks.append(block)

    # --- MONTAGEM DA MENSAGEM FINAL ---
    total_duration = format_duration(time.time() - start_time)
    header_icon = "⚠️" if global_stats["failure"] > 0 or global_stats["refresh_failure"] > 0 or alerted_tenants else "📊"
    
    skipped_str = f" | ⏭️ Pulados: {global_stats['skipped']}" if global_stats["skipped"] > 0 else ""
    
    final_msg = (
        f"{header_icon} *RELATÓRIO DE CARGA: {batch_date}*\n"
        f"⏱️ Tempo Total: {total_duration}\n"
        f"🏁 ETL OK: {global_stats['success']} | ❌ ETL falhou: {global_stats['failure']} | ⚠️ Refresh falhou: {global_stats['refresh_failure']}{skipped_str}\n"
        f"📉 Linhas Totais: {global_stats['total_rows']}\n\n"
        f"━━━━━━━━━━━━━━━━\n"
    )

    final_msg += "\n\n".join(report_blocks)
    if secret_status == "ERROR":
        final_msg += f"\n\n{secret_notice}"

    log.info("Enviando relatório detalhado para o Telegram...")
    log.info(final_msg) 
    
    send_telegram_text(final_msg, parse_mode="Markdown")
    
    log.info("💤 Bateria Noturna Finalizada.")


if __name__ == "__main__":
    run_nightly_batch()
