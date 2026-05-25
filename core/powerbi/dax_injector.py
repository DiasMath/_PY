import os
import json
import logging
import shutil
import glob
from pathlib import Path
from string import Template
from datetime import datetime

# INTEGRAÇÃO COM O ECOSSISTEMA DATAMAT:
from core.env import load_tenant_env, ROOT_DIR

log = logging.getLogger(__name__)

class PowerBIModelModifier:
    def __init__(self, medidas_path: str, cliente_config_path: str):
        self.medidas_path = ROOT_DIR / medidas_path if not Path(medidas_path).is_absolute() else Path(medidas_path)
        self.cliente_config_path = ROOT_DIR / cliente_config_path if not Path(cliente_config_path).is_absolute() else Path(cliente_config_path)
        self.bim_path = None

    def load_configs(self) -> tuple[list, dict]:
        """Carrega e valida os templates de medidas (Base + Customizadas) e config do cliente."""
        if not self.medidas_path.exists():
            raise FileNotFoundError(f"Template de medidas não encontrado: {self.medidas_path}")
        if not self.cliente_config_path.exists():
            raise FileNotFoundError(f"Configuração do cliente não encontrada: {self.cliente_config_path}")

        # 1. Carrega as Configurações e a Base Global
        with open(self.cliente_config_path, "r", encoding="utf-8") as f:
            cliente_config = json.load(f)
            
        with open(self.medidas_path, "r", encoding="utf-8") as f:
            medidas_base = json.load(f)

        if not isinstance(medidas_base, list):
            raise ValueError("O template de medidas deve ser uma lista JSON (array).")

        # =================================================================
        # LÓGICA DE FILTROS E EXCLUSÕES DO CLIENTE (BLACKLIST)
        # =================================================================
        # Cenário A: O cliente quer ignorar TODA a base global?
        if cliente_config.get("ignorar_template_base", False):
            log.info(f"O tenant {cliente_config.get('cliente')} ignorou todo o template base global.")
            medidas_base = []
        else:
            # Cenário B: O cliente quer ignorar apenas algumas medidas específicas?
            medidas_ignoradas = cliente_config.get("medidas_ignoradas", [])
            if medidas_ignoradas:
                medidas_base = [m for m in medidas_base if m["name"] not in medidas_ignoradas]
                log.info(f"Ignorando as seguintes medidas base para este tenant: {medidas_ignoradas}")

        # =================================================================
        # 2. INJEÇÃO DE MEDIDAS CUSTOMIZADAS DO CLIENTE (OVERRIDE)
        # =================================================================
        custom_medidas_path = self.cliente_config_path.parent / "measures_custom.json"
        
        if custom_medidas_path.exists():
            with open(custom_medidas_path, "r", encoding="utf-8") as f:
                medidas_custom = json.load(f)
                
            if not isinstance(medidas_custom, list):
                raise ValueError(f"O ficheiro {custom_medidas_path.name} deve ser uma lista JSON.")
                
            medidas_dict = {m["name"]: m for m in medidas_base if "name" in m}
            
            for cm in medidas_custom:
                if "name" not in cm:
                    raise ValueError(f"Medida customizada sem 'name' obrigatório: {cm}")
                medidas_dict[cm["name"]] = cm
                
            medidas_base = list(medidas_dict.values())
            log.info(f"Integradas {len(medidas_custom)} medidas customizadas exclusivas do tenant.")

        # 3. VALIDAÇÕES FINAIS
        for medida in medidas_base:
            if "name" not in medida:
                raise ValueError(f"Uma das medidas no template está sem o campo obrigatório 'name': {medida}")

        if "tabela_destino" not in cliente_config:
            raise ValueError("O ficheiro de configuração do cliente não possui 'tabela_destino'.")
            
        if "cliente" not in cliente_config:
            raise ValueError("O ficheiro de configuração do cliente não possui a chave 'cliente'.")
            
        if "parametros" not in cliente_config:
            cliente_config["parametros"] = {}

        return medidas_base, cliente_config

    def process_measure_templates(self, medidas_base: list, parametros: dict) -> list:
        processed_measures = []
        for medida in medidas_base:
            processed_measure = json.loads(json.dumps(medida))
            campos_texto = ["expression", "formatString", "displayFolder", "description"]
            
            for campo in campos_texto:
                if campo in processed_measure and isinstance(processed_measure[campo], str):
                    template = Template(processed_measure[campo])
                    processed_measure[campo] = template.safe_substitute(parametros)
            
            processed_measures.append(processed_measure)
        return processed_measures

    def find_target_table(self, model_data: dict, tabela_destino: str) -> dict:
        try:
            tabelas = model_data.get("model", {}).get("tables", [])
        except AttributeError:
            return None
            
        for tabela in tabelas:
            if tabela.get("name") == tabela_destino:
                if "measures" not in tabela:
                    tabela["measures"] = []
                return tabela
        return None

    def apply_idempotent_logic(self, processed_measures: list, target_table: dict) -> tuple[int, int, int]:
        insert_count = skip_count = update_count = 0
        existing_measures = target_table["measures"]
        existing_map = {m["name"]: idx for idx, m in enumerate(existing_measures)}

        for new_measure in processed_measures:
            measure_name = new_measure["name"]
            
            if measure_name not in existing_map:
                existing_measures.append(new_measure)
                insert_count += 1
                log.info(f"INSERT: Medida '{measure_name}' adicionada com sucesso.")
            else:
                idx = existing_map[measure_name]
                current_measure = existing_measures[idx]
                
                # Campos monitorizados para disparar o Update
                campos_comparacao = ["expression", "formatString", "displayFolder", "description", "isHidden"]
                is_identical = all(new_measure.get(c, "") == current_measure.get(c, "") for c in campos_comparacao)
                
                if is_identical:
                    skip_count += 1
                    log.info(f"SKIP: Medida '{measure_name}' já existe e está idêntica. Nenhuma alteração.")
                else:
                    for campo in campos_comparacao:
                        if campo in new_measure:
                            current_measure[campo] = new_measure[campo]
                    update_count += 1
                    log.info(f"UPDATE: Medida '{measure_name}' substituída devido a alterações.")

        return insert_count, skip_count, update_count

    def create_backup(self):
        if not self.bim_path.exists():
            return
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = self.bim_path.with_name(f"{self.bim_path.name}.backup_{timestamp}")
        
        try:
            shutil.copy2(self.bim_path, backup_path)
            log.info(f"Backup criado: {backup_path.name}")
        except Exception as e:
            log.error(f"Falha ao criar backup: {e}")
            raise
            
        backups = sorted(glob.glob(f"{self.bim_path}.backup_*"))
        if len(backups) > 5:
            for old_backup in backups[:-5]:
                os.remove(old_backup)
                log.info(f"Backup antigo removido: {Path(old_backup).name}")

    def save_model(self, model_data: dict):
        self.bim_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.bim_path, "w", encoding="utf-8") as f:
            json.dump(model_data, f, indent=2, ensure_ascii=False)
        log.info(f"Model.bim guardado com sucesso em: {self.bim_path}")

    def execute(self) -> bool:
        try:
            log.info("Iniciando injeção de medidas no Power BI...")
            medidas_base, config_cliente = self.load_configs()
            
            tenant_id = config_cliente["cliente"]
            load_tenant_env(tenant_id)

            model_bim_env = os.getenv("MODEL_BIM_PATH")
            if model_bim_env:
                self.bim_path = Path(model_bim_env)
            else:
                base_path = os.getenv("BIM_BASE_PATH")
                rel_path = config_cliente.get("caminho_bim_relativo")
                if not base_path or not rel_path:
                    raise ValueError("Configure MODEL_BIM_PATH ou (BIM_BASE_PATH + caminho_bim_relativo) no .env.")
                self.bim_path = Path(base_path) / rel_path

            if not self.bim_path.exists():
                raise FileNotFoundError(f"Ficheiro Model.bim não encontrado: {self.bim_path}")

            processed_measures = self.process_measure_templates(medidas_base, config_cliente["parametros"])
            
            with open(self.bim_path, "r", encoding="utf-8") as f:
                model_data = json.load(f)

            tabela_destino = config_cliente["tabela_destino"]
            target_table = self.find_target_table(model_data, tabela_destino)
            
            if not target_table:
                raise ValueError(f"Tabela '{tabela_destino}' não encontrada.")

            inserts, skips, updates = self.apply_idempotent_logic(processed_measures, target_table)
            
            if inserts > 0 or updates > 0:
                self.create_backup()
                self.save_model(model_data)
                log.info(f"Finalizado. Resumo: {inserts} inserções, {updates} atualizações, {skips} skips.")
            else:
                log.info(f"Finalizado. Resumo: Todas as {skips} medidas já estavam idênticas. Model.bim intocado.")
                
            return True
        except Exception as e:
            log.error(f"Erro durante a execução do Dax Injector: {e}", exc_info=True)
            return False