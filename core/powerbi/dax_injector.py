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

    def _carregar_todas_medidas_da_pasta(self, caminho_pasta: Path) -> list:
        """Varre uma pasta e subpastas procurando por arquivos .json e consolida as medidas."""
        medidas_consolidadas = []
        if not caminho_pasta.exists():
            return medidas_consolidadas

        # Procura por todos os arquivos .json recursivamente dentro da pasta fornecida
        arquivos_json = caminho_pasta.glob("**/*.json")
        
        for arquivo in arquivos_json:
            # Pula o config.json do cliente se estiver escaneando a pasta do tenant
            if arquivo.name == "config.json":
                continue
                
            try:
                with open(arquivo, "r", encoding="utf-8") as f:
                    conteudo = json.load(f)
                    if isinstance(conteudo, list):
                        medidas_consolidadas.extend(conteudo)
                        log.info(f"📂 Arquivo de medidas carregado: {arquivo.relative_to(ROOT_DIR)}")
                    else:
                        log.warning(f"⚠️ O arquivo {arquivo.name} foi ignorado pois não contém uma lista JSON.")
            except Exception as e:
                log.error(f"❌ Erro ao ler o arquivo de medidas {arquivo.name}: {e}")
                raise

        return medidas_consolidadas

    def load_configs(self) -> tuple[list, dict]:
        """Carrega as configurações do cliente e consolida os templates de pastas modulares."""
        if not self.cliente_config_path.exists():
            raise FileNotFoundError(f"Configuração do cliente não encontrada: {self.cliente_config_path}")

        # 1. Carrega as Configurações do Cliente Primeiro
        with open(self.cliente_config_path, "r", encoding="utf-8") as f:
            cliente_config = json.load(f)

        # =================================================================
        # 2. CARREGAMENTO MODULAR DO TEMPLATE GLOBAL (PASTA OU ARQUIVO)
        # =================================================================
        medidas_base = []
        if not cliente_config.get("ignorar_template_base", False):
            if self.medidas_path.is_dir():
                medidas_base = self._carregar_todas_medidas_da_pasta(self.medidas_path)
            elif self.medidas_path.is_file():
                with open(self.medidas_path, "r", encoding="utf-8") as f:
                    medidas_base = json.load(f)
            
            log.info(f"Total de medidas carregadas do template global: {len(medidas_base)}")
        else:
            log.info(f"O tenant {cliente_config.get('cliente')} ignorou todo o template base global.")

        # =================================================================
        # LÓGICA DE FILTROS E EXCLUSÕES DO CLIENTE (BLACKLIST)
        # =================================================================
        medidas_ignoradas = cliente_config.get("medidas_ignoradas", [])
        if medidas_ignoradas:
            medidas_base = [m for m in medidas_base if m.get("name") not in medidas_ignoradas]
            log.info(f"Ignorando as seguintes medidas base para este tenant: {medidas_ignoradas}")

        # =================================================================
        # 3. INJEÇÃO DE MEDIDAS CUSTOMIZADAS DO CLIENTE (PASTA POWERBI RAIZ)
        # =================================================================
        pasta_powerbi_cliente = ROOT_DIR / "tenants" / cliente_config["cliente"] / "powerbi"
        arquivo_custom_antigo = pasta_powerbi_cliente / "measures_custom.json"
        
        medidas_custom = []
        
        # O robô agora varre qualquer pasta que estiver dentro do powerbi do cliente
        if pasta_powerbi_cliente.exists() and pasta_powerbi_cliente.is_dir():
            medidas_custom = self._carregar_todas_medidas_da_pasta(pasta_powerbi_cliente)
        elif arquivo_custom_antigo.exists():
            with open(arquivo_custom_antigo, "r", encoding="utf-8") as f:
                medidas_custom = json.load(f)
                
        # Se houver medidas customizadas, faz a mesclagem (Override)
        if medidas_custom:
            medidas_dict = {m["name"]: m for m in medidas_base if "name" in m}
            
            for cm in medidas_custom:
                if "name" not in cm:
                    raise ValueError(f"Medida customizada sem 'name' obrigatório: {cm}")
                medidas_dict[cm["name"]] = cm
                
            medidas_base = list(medidas_dict.values())
            log.info(f"Integradas {len(medidas_custom)} medidas customizadas exclusivas do tenant.")

        # 4. VALIDAÇÕES FINAIS
        for medida in medidas_base:
            if "name" not in medida:
                raise ValueError(f"Uma das medidas carregadas está sem o campo obrigatório 'name': {medida}")

        if "tabela_destino" not in cliente_config:
            raise ValueError("O arquivo de configuração do cliente não possui 'tabela_destino'.")
            
        if "cliente" not in cliente_config:
            raise ValueError("O arquivo de configuração do cliente não possui a chave 'cliente'.")
            
        if "parametros" not in cliente_config:
            cliente_config["parametros"] = {}

        return medidas_base, cliente_config

    def process_measure_templates(self, medidas_base: list, parametros: dict) -> list:
        processed_measures = []
        for medida in medidas_base:
            processed_measure = json.loads(json.dumps(medida))
            campos_texto = ["expression", "formatString", "displayFolder", "description"]
            
            for campo in campos_texto:
                if campo in processed_measure:
                    # Se o campo for uma lista (ex: expression formatada em linhas), junta com \n
                    valor_bruto = processed_measure[campo]
                    if isinstance(valor_bruto, list):
                        valor_bruto = "\n".join(valor_bruto)
                    
                    # Substitui as variáveis (placeholders) se for uma string válida
                    if isinstance(valor_bruto, str):
                        template = Template(valor_bruto)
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

        # Função auxiliar inteligente para limpar e normalizar dados antes de comparar
        def _normalizar_texto(valor):
            if isinstance(valor, list):
                # Se for uma lista (como o Power BI gosta de salvar), converte para texto
                valor = "\n".join(str(v) for v in valor)
            if valor is None:
                return ""
            # Padroniza quebras de linha do Windows e limpa espaços soltos nas pontas
            return str(valor).replace("\r\n", "\n").strip()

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
                is_identical = True
                
                for campo in campos_comparacao:
                    if campo == "isHidden":
                        # Trata o campo oculto (booleano) evitando erros se estiver ausente
                        val_new = bool(new_measure.get(campo, False))
                        val_curr = bool(current_measure.get(campo, False))
                        if val_new != val_curr:
                            is_identical = False
                            break
                    else:
                        # Compara os textos aplicando o nosso "filtro de limpeza"
                        val_new = _normalizar_texto(new_measure.get(campo))
                        val_curr = _normalizar_texto(current_measure.get(campo))
                        if val_new != val_curr:
                            is_identical = False
                            break
                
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
            
            # =================================================================
            # FAILSAFE: VERIFICAÇÃO DE STATE DRIFT (Evita sobrescrever trabalho)
            # =================================================================
            # Pega o timestamp (em Unix Epoch) da última modificação do Power BI
            bim_mtime = os.path.getmtime(self.bim_path)
            
            # Acha o arquivo JSON customizado mais recente desse cliente
            pasta_powerbi_cliente = ROOT_DIR / "tenants" / tenant_id / "powerbi"
            arquivos_json_cliente = list(pasta_powerbi_cliente.glob("**/*.json"))
            
            if arquivos_json_cliente:
                # Pega a data de modificação do JSON mais recente
                json_mais_recente_mtime = max(os.path.getmtime(f) for f in arquivos_json_cliente)
                
                # Se o Power BI foi editado DEPOIS dos arquivos JSON, temos State Drift!
                # (Damos uma margem de segurança de 60 segundos)
                if bim_mtime > (json_mais_recente_mtime + 60):
                    data_pbi = datetime.fromtimestamp(bim_mtime).strftime('%Y-%m-%d %H:%M:%S')
                    data_json = datetime.fromtimestamp(json_mais_recente_mtime).strftime('%Y-%m-%d %H:%M:%S')
                    mensagem_erro = (
                        f"🚨 STATE DRIFT DETECTADO NO TENANT {tenant_id}! 🚨\n"
                        f"O arquivo Model.bim foi alterado manualmente no Power BI em {data_pbi}.\n"
                        f"Os seus arquivos de código (.json) são mais antigos ({data_json}).\n"
                        f"AÇÃO: Rode o 'extrator_medidas.py' primeiro para salvar as mudanças, ou o seu código destruirá o trabalho manual."
                    )
                    log.error(mensagem_erro)
                    return False # Aborta a injeção silenciosamente para proteger o arquivo!
            # =================================================================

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