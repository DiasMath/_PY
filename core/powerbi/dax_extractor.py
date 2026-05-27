#TODO - Analisar melhor e pensar em uma estratégia para implementar essa lógica.

import os
import sys
import json
import logging
import datetime
from pathlib import Path

# INTEGRAÇÃO COM O ECOSSISTEMA DATAMAT:
from core.env import load_tenant_env, ROOT_DIR

try:
    from core.alerts.observer import observer
except ImportError as e:
    print(f"[ERRO CRÍTICO] Falha ao importar core.alerts.observer: {e}")
    sys.exit(1)

log = logging.getLogger(__name__)

class PowerBIMeasureExtractor:
    def __init__(self, cliente_config_path: str):
        self.cliente_config_path = ROOT_DIR / cliente_config_path if not Path(cliente_config_path).is_absolute() else Path(cliente_config_path)
        self.bim_path = None

    def execute(self) -> bool:
        try:
            # 1. Carrega as Configurações do Cliente
            if not self.cliente_config_path.exists():
                raise FileNotFoundError(f"Configuração não encontrada: {self.cliente_config_path}")
                
            with open(self.cliente_config_path, "r", encoding="utf-8") as f:
                cliente_config = json.load(f)
                
            tenant_id = cliente_config["cliente"]
            tabela_destino = cliente_config["tabela_destino"]
            load_tenant_env(tenant_id)

            # 2. Localiza o Model.bim
            model_bim_env = os.getenv("MODEL_BIM_PATH")
            if model_bim_env:
                self.bim_path = Path(model_bim_env)
            else:
                base_path = os.getenv("BIM_BASE_PATH")
                rel_path = cliente_config.get("caminho_bim_relativo")
                if not base_path or not rel_path:
                    raise ValueError(f"Caminho do BIM não configurado para {tenant_id}.")
                self.bim_path = Path(base_path) / rel_path

            if not self.bim_path.exists():
                return False

            # 3. Lê o Model.bim e encontra a tabela destino
            with open(self.bim_path, "r", encoding="utf-8") as f:
                model_data = json.load(f)
                
            tabelas = model_data.get("model", {}).get("tables", [])
            tabela_alvo = next((t for t in tabelas if t.get("name") == tabela_destino), None)
            
            if not tabela_alvo or "measures" not in tabela_alvo:
                return True

            medidas_extraidas = tabela_alvo["measures"]

            # 4. Salva no JSON (Idempotência: Só salva se houver diferença real)
            pasta_powerbi_cliente = ROOT_DIR / "tenants" / tenant_id / "powerbi"
            arquivo_saida = pasta_powerbi_cliente / "measures_custom.json"
            
            # Formata as medidas para ficarem limpas
            medidas_limpas = []
            for m in medidas_extraidas:
                medida_limpa = {k: v for k, v in m.items() if k in ["name", "expression", "formatString", "displayFolder", "description", "isHidden"]}
                medidas_limpas.append(medida_limpa)

            # Verifica se já existe e se é idêntico para não sujar o 'git status'
            if arquivo_saida.exists():
                with open(arquivo_saida, "r", encoding="utf-8") as f:
                    medidas_atuais = json.load(f)
                if json.dumps(medidas_atuais, sort_keys=True) == json.dumps(medidas_limpas, sort_keys=True):
                    return True # Skip silencioso (Idêntico)

            # Grava as novas medidas
            with open(arquivo_saida, "w", encoding="utf-8") as f:
                json.dump(medidas_limpas, f, indent=2, ensure_ascii=False)
                
            return True

        except Exception as e:
            log.error(f"❌ Erro ao extrair medidas: {e}", exc_info=True)
            return False

# =============================================================================
# GERENCIADOR DE EXECUÇÃO NOTURNA (COM TELEGRAM)
# =============================================================================
if __name__ == "__main__":
    log_buffer = []
    has_error = False
    start_time = datetime.datetime.now()

    def log_event(msg, status="INFO"):
        global has_error
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        if status == "SUCCESS": 
            icon = "✅"
        elif status == "ERROR": 
            icon = "❌"
            has_error = True
        elif status == "WARNING":
            icon = "⚠️"
        else: 
            icon = "ℹ️"
        
        formatted_msg = f"{icon} {msg}"
        print(f"[{timestamp}] {formatted_msg}")
        log_buffer.append(formatted_msg)

    log_event("Iniciando varredura noturna de Extração de DAX (GitOps)...", "INFO")

    all_tenants_dirs = [d for d in (ROOT_DIR / "tenants").iterdir() if d.is_dir() and not d.name.startswith('_')]
    tenants_to_run = [t.name for t in all_tenants_dirs if (t / "powerbi" / "config" / "config.json").exists() or (t / "powerbi" / "config.json").exists()]
    
    if not tenants_to_run:
        log_event("Nenhum cliente com 'config.json' do Power BI encontrado para varredura.", "WARNING")

    for tenant in tenants_to_run:
        try:
            # Procura o config na pasta config/ ou na raiz do powerbi
            config_path = ROOT_DIR / "tenants" / tenant / "powerbi" / "config" / "config.json"
            if not config_path.exists():
                config_path = ROOT_DIR / "tenants" / tenant / "powerbi" / "config.json"
                
            extractor = PowerBIMeasureExtractor(str(config_path))
            if extractor.execute():
                log_event(f"Tenant {tenant}: Processado com sucesso.", "SUCCESS")
            else:
                log_event(f"Tenant {tenant}: Falha na leitura do Model.bim.", "ERROR")
        except Exception as e:
            log_event(f"Tenant {tenant}: Erro inesperado -> {e}", "ERROR")

    # =============================================================================
    # FINALIZAÇÃO E ENVIO (PADRÃO DATAMAT)
    # =============================================================================
    duration = datetime.datetime.now() - start_time
    
    msg = "📊 RELATÓRIO DE EXTRAÇÃO DAX (GitOps)\n"
    msg += f"📅 Data: {start_time.strftime('%d/%m/%Y %H:%M')}\n"
    msg += f"⏱️ Duração: {str(duration).split('.')[0]}\n"
    msg += "-" * 20 + "\n"
    
    body = "\n".join(log_buffer)
    msg += body
    
    msg += "\n" + ("-" * 20) + "\n"
    if has_error:
        msg += "🚨 STATUS: FALHA"
    else:
        msg += "✅ STATUS: SUCESSO"
        
    try:
        sucesso_telegram = observer.notify_system_event(
            subject="Relatório de Extrator DAX", 
            message=msg, 
            is_error=has_error, 
            parse_mode=None 
        )
        
        if not sucesso_telegram:
            aviso = f"[{datetime.datetime.now()}] AVISO: O envio para o Telegram falhou. Verifique as credenciais no .env.\n"
            print(aviso)
            try:
                log_file = ROOT_DIR / "scripts" / "telegram_dax_errors.log"
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(aviso)
                print(f"[SISTEMA] Log de erro guardado em: {log_file}")
            except Exception as write_err:
                print(f"Falha ao guardar log de erro: {write_err}")
                
    except Exception as e:
        print(f"[ERRO CRÍTICO] O sistema de notificação falhou completamente: {e}")
        
    print("[SISTEMA] Processo finalizado.")
    sys.exit(1 if has_error else 0)