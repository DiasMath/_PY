"""
DataMat Validate — Pré-validação de tenants antes de executar pipelines.

Responsabilidades:
  - Verificar existência de arquivos de configuração (.env, jobs.py, mappings.py)
  - Validar variáveis de ambiente obrigatórias
  - Testar parse dos módulos jobs.py e mappings.py
  - Validar estrutura de auth configs em cada job
  - Testar saúde do token de autenticação (OAuth2/API Key/Basic)
  - Testar conectividade com banco de dados (SELECT 1)
  - Testar acessibilidade da API (GET mínimo)

Uso:
  from core.validate import TenantValidator

  validator = TenantValidator("LOJAJUNTOS")
  results = validator.run_all()

  for r in results:
      print(f"[{'PASS' if r.passed else 'FAIL'}] {r.name}: {r.detail}")

  if not all(r.passed for r in results):
      sys.exit(1)

Integração com nightly:
  O master_nightly.py chama TenantValidator antes de cada tenant.
  Se qualquer check falhar, o tenant é pulado e o motivo é logado.
"""
import importlib
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

import requests
from core.errors.exceptions import InvalidGrantError

log = logging.getLogger(__name__)

# Diretório raiz do projeto (sobe de core/)
ROOT_DIR = Path(__file__).resolve().parent.parent

# Variáveis de ambiente obrigatórias por contexto
REQUIRED_GLOBAL_VARS = ["DB_URL"]
REQUIRED_TENANT_VARS = ["DB_STG_NAME", "DB_DW_NAME"]
REQUIRED_API_VARS = ["API_BASE_URL"]


@dataclass
class CheckResult:
    """Resultado de um check de validação."""
    name: str
    passed: bool
    detail: str
    skipped: bool = False
    error_code: Optional[str] = None


class TenantValidator:
    """
    Validador de pré-requisitos para um tenant específico.

    Executa 7 checks independentes:
      1. env_files    — Arquivos .env, jobs.py, mappings.py existem
      2. env_vars     — Variáveis obrigatórias estão definidas
      3. jobs_parse   — jobs.py importa sem erro, JOBS é lista de Job
      4. auth_structure — Auth configs de cada job são estruturalmente válidos
      5. auth_health  — Token de autenticação é válido (não expirado)
      6. db_connectivity — Conexão com banco funciona (SELECT 1)
      7. api_reachability — API responde (GET com timeout)

    Fluxo de dependência:
      Se env_files falha → env_vars, jobs_parse, auth_structure são SKIP
      Se env_vars falha → db_connectivity, api_reachability são SKIP
      Se jobs_parse falha → auth_structure é SKIP
    """

    def __init__(self, tenant_id: str):
        """
        Inicializa o validator para um tenant.

        Args:
            tenant_id: ID do tenant (ex: "LOJAJUNTOS"). Deve existir em tenants/{id}/.
        """
        self.tenant_id = tenant_id
        self.tenant_dir = ROOT_DIR / "tenants" / tenant_id
        self.config_dir = self.tenant_dir / "config"
        self.pipelines_dir = self.tenant_dir / "pipelines"

        # Caminhos esperados
        self.env_path = self.config_dir / ".env"
        self.jobs_path = self.pipelines_dir / "jobs.py"
        self.mappings_path = self.pipelines_dir / "mappings.py"

        # Resultados acumulados (usado para decidir skips)
        self._results: List[CheckResult] = []
        self._env_loaded = False
        self._jobs_loaded = False
        self._jobs_module = None

    # ------------------------------------------------------------------
    # Checks individuais
    # ------------------------------------------------------------------

    def check_env_files(self) -> CheckResult:
        """
        Check 1: Verifica se os arquivos de configuração existem.

        Procura:
          - tenants/{id}/config/.env
          - tenants/{id}/pipelines/jobs.py
          - tenants/{id}/pipelines/mappings.py

        Returns:
            CheckResult com passed=True se todos existirem.
        """
        missing = []
        if not self.env_path.exists():
            missing.append(".env")
        if not self.jobs_path.exists():
            missing.append("jobs.py")
        if not self.mappings_path.exists():
            missing.append("mappings.py")

        if missing:
            return CheckResult(
                name="env_files",
                passed=False,
                detail=f"Arquivos não encontrados: {', '.join(missing)} — caminho: {self.tenant_dir}"
            )

        return CheckResult(
            name="env_files",
            passed=True,
            detail=".env, jobs.py, mappings.py encontrados"
        )

    def check_env_vars(self) -> CheckResult:
        """
        Check 2: Verifica se as variáveis de ambiente obrigatórias estão definidas.

        Verifica:
          - Globais: DB_URL
          - Tenant: DB_STG_NAME, DB_DW_NAME
          - API (se existir): API_BASE_URL

        Returns:
            CheckResult com passed=True se todas obrigatórias estiverem definidas.
        """
        missing = []

        # Globais
        for var in REQUIRED_GLOBAL_VARS:
            if not os.getenv(var):
                missing.append(var)

        # Tenant
        for var in REQUIRED_TENANT_VARS:
            if not os.getenv(var):
                missing.append(var)

        # API — só é obrigatória se houver jobs do tipo 'api'
        if self._has_api_jobs():
            for var in REQUIRED_API_VARS:
                if not os.getenv(var):
                    missing.append(var)

        if missing:
            return CheckResult(
                name="env_vars",
                passed=False,
                detail=f"Variáveis faltando: {', '.join(missing)}"
            )

        return CheckResult(
            name="env_vars",
            passed=True,
            detail=f"{len(REQUIRED_GLOBAL_VARS + REQUIRED_TENANT_VARS)} variáveis obrigatórias definidas"
        )

    def check_jobs_parse(self) -> CheckResult:
        """
        Check 3: Importa jobs.py e valida a estrutura.

        Verifica:
          - Módulo importa sem erro de sintaxe
          - Variável JOBS existe e é uma lista
          - Cada item da lista tem os campos obrigatórios de um Job

        Returns:
            CheckResult com passed=True se parse OK.
        """
        if not self.jobs_path.exists():
            return CheckResult(
                name="jobs_parse",
                passed=False,
                detail="jobs.py não encontrado",
                skipped=True
            )

        try:
            # Importa o módulo do tenant
            module_name = f"tenants.{self.tenant_id}.pipelines.jobs"
            spec = importlib.util.spec_from_file_location(module_name, str(self.jobs_path))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            self._jobs_module = module

            # Verifica se JOBS existe e é lista
            jobs = getattr(module, "JOBS", None)
            if jobs is None:
                return CheckResult(
                    name="jobs_parse",
                    passed=False,
                    detail="Variável JOBS não encontrada em jobs.py"
                )

            if not isinstance(jobs, list):
                return CheckResult(
                    name="jobs_parse",
                    passed=False,
                    detail=f"JOBS deve ser uma lista, encontrado: {type(jobs).__name__}"
                )

            # Valida campos obrigatórios de cada job
            errors = []
            for i, job in enumerate(jobs):
                job_name = getattr(job, "name", f"job_{i}")
                job_type = getattr(job, "type", None)
                job_map = getattr(job, "map_id", None)
                job_table = getattr(job, "table", None)

                missing_fields = []
                if not job_type:
                    missing_fields.append("type")
                if not job_map:
                    missing_fields.append("map_id")
                if not job_table:
                    missing_fields.append("table")

                if missing_fields:
                    errors.append(f"Job '{job_name}': campos faltando ({', '.join(missing_fields)})")

            if errors:
                return CheckResult(
                    name="jobs_parse",
                    passed=False,
                    detail=f"{len(errors)} erro(s): {'; '.join(errors[:3])}"
                )

            self._jobs_loaded = True
            return CheckResult(
                name="jobs_parse",
                passed=True,
                detail=f"{len(jobs)} jobs carregados, 0 erros de sintaxe"
            )

        except SyntaxError as e:
            return CheckResult(
                name="jobs_parse",
                passed=False,
                detail=f"Erro de sintaxe em jobs.py: {e}"
            )
        except Exception as e:
            return CheckResult(
                name="jobs_parse",
                passed=False,
                detail=f"Erro ao importar jobs.py: {e}"
            )

    def check_auth_structure(self) -> CheckResult:
        """
        Check 4: Valida a estrutura do auth_config de cada job.

        Usa validate_auth_config() da factory para verificar se os campos
        obrigatórios estão presentes (estrutura, não valores de env).

        Returns:
            CheckResult com passed=True se todos os auth configs são válidos.
        """
        if not self._jobs_module:
            return CheckResult(
                name="auth_structure",
                passed=False,
                detail="Módulo jobs.py não carregado",
                skipped=True
            )

        from core.auth.factory import validate_auth_config

        jobs = getattr(self._jobs_module, "JOBS", [])
        errors = []

        for job in jobs:
            job_name = getattr(job, "name", "unknown")
            auth = getattr(job, "auth", None)

            # Só valida se o job tem auth configurado
            if auth:
                job_errors = validate_auth_config(job_name, auth)
                errors.extend(job_errors)

        if errors:
            return CheckResult(
                name="auth_structure",
                passed=False,
                detail=f"{len(errors)} erro(s): {'; '.join(errors[:3])}"
            )

        return CheckResult(
            name="auth_structure",
            passed=True,
            detail="Todos os auth configs são estruturalmente válidos"
        )

    def check_auth_health(self) -> CheckResult:
        """
        Check 5: Testa a saúde do token de autenticação.

        Para cada tipo de auth:
          - OAuth2: verifica se o token existe e não expirou
          - API Key: verifica se a chave está definida
          - Basic Auth: verifica se username/password estão definidos

        Returns:
            CheckResult com passed=True se o token é válido.
        """
        if not self._jobs_module:
            return CheckResult(
                name="auth_health",
                passed=False,
                detail="Módulo jobs.py não carregado",
                skipped=True
            )

        from core.auth.factory import create_auth_client

        jobs = getattr(self._jobs_module, "JOBS", [])
        # Coleta auth configs únicas (evita testar o mesmo token várias vezes)
        tested = set()
        errors = []
        error_code = None

        for job in jobs:
            auth = getattr(job, "auth", None)
            if not auth:
                continue

            kind = auth.get("kind", "none")
            if kind in ("none", "service_account"):
                continue

            # Chave de deduplicação: client_id ou key_env
            dedup_key = auth.get("client_id_env", auth.get("key_env", kind))
            if dedup_key in tested:
                continue
            tested.add(dedup_key)

            try:
                client = create_auth_client(auth)
                if client:
                    client.check_health()
            except Exception as e:
                errors.append(f"{kind}: {e}")
                if isinstance(e, InvalidGrantError):
                    error_code = "invalid_grant"

        if errors:
            return CheckResult(
                name="auth_health",
                passed=False,
                detail=f"{len(errors)} falha(s): {'; '.join(errors[:3])}",
                error_code=error_code,
            )

        if not tested:
            return CheckResult(
                name="auth_health",
                passed=True,
                detail="Nenhum auth configurado (jobs sem autenticação)"
            )

        return CheckResult(
            name="auth_health",
            passed=True,
            detail=f"{len(tested)} credencial(is) válida(s)"
        )

    def check_db_connectivity(self) -> CheckResult:
        """
        Check 6: Testa conectividade com o banco de dados.

        Cria uma engine via get_db_engine() e executa SELECT 1.

        Returns:
            CheckResult com passed=True se a conexão funciona.
        """
        # Verifica se DB_URL está definida
        if not os.getenv("DB_URL"):
            return CheckResult(
                name="db_connectivity",
                passed=False,
                detail="DB_URL não definida",
                skipped=True
            )

        try:
            from sqlalchemy import create_engine, text

            db_url = os.getenv("DB_URL")
            if '{db}' in db_url:
                db_name = os.getenv("DB_DW_NAME", "default_db")
                db_url = db_url.format(db=db_name)

            engine = create_engine(db_url, pool_pre_ping=True)

            with engine.connect() as conn:
                result = conn.execute(text("SELECT 1"))
                row = result.fetchone()
                if row and row[0] == 1:
                    return CheckResult(
                        name="db_connectivity",
                        passed=True,
                        detail=f"Conexão com {os.getenv('DB_DW_NAME', 'default_db')} OK"
                    )
                else:
                    return CheckResult(
                        name="db_connectivity",
                        passed=False,
                        detail=f"Query retornou resultado inesperado: {row}"
                    )

        except Exception as e:
            return CheckResult(
                name="db_connectivity",
                passed=False,
                detail=f"Falha na conexão: {e}"
            )

    def check_api_reachability(self) -> CheckResult:
        """
        Check 7: Testa se a API é acessível.

        Faz um GET mínimo para API_BASE_URL com timeout de 10s.

        Returns:
            CheckResult com passed=True se a API responde (qualquer HTTP status).
        """
        base_url = os.getenv("API_BASE_URL")
        if not base_url:
            return CheckResult(
                name="api_reachability",
                passed=False,
                detail="API_BASE_URL não definida",
                skipped=True
            )

        try:
            start = time.time()
            resp = requests.get(
                base_url,
                timeout=10,
                allow_redirects=False
            )
            elapsed_ms = int((time.time() - start) * 1000)

            # Qualquer resposta HTTP (mesmo 401/403) significa que a API está acessível
            # 401/403 = API existe mas precisa de auth (normal)
            # 200 = API totalmente acessível
            return CheckResult(
                name="api_reachability",
                passed=True,
                detail=f"API respondeu HTTP {resp.status_code} ({elapsed_ms}ms)"
            )

        except requests.exceptions.Timeout:
            return CheckResult(
                name="api_reachability",
                passed=False,
                detail=f"Timeout após 10s — URL: {base_url}"
            )
        except requests.exceptions.ConnectionError as e:
            return CheckResult(
                name="api_reachability",
                passed=False,
                detail=f"Falha de conexão: {e}"
            )
        except Exception as e:
            return CheckResult(
                name="api_reachability",
                passed=False,
                detail=f"Erro inesperado: {e}"
            )

    # ------------------------------------------------------------------
    # Orquestração
    # ------------------------------------------------------------------

    def run_all(self) -> List[CheckResult]:
        """
        Executa todos os checks na ordem correta, respeitando dependências.

        Fluxo:
          1. check_env_files — se falhar, pula todos os seguintes
          2. Carrega env do tenant (sandbox)
          3. check_env_vars — se falhar, pula db/api
          4. check_jobs_parse — se falhar, pula auth_structure
          5. check_auth_structure
          6. check_auth_health
          7. check_db_connectivity
          8. check_api_reachability

        Returns:
            Lista de CheckResult com todos os resultados.
        """
        self._results = []

        # --- Check 1: Arquivos ---
        r = self.check_env_files()
        self._results.append(r)

        if not r.passed:
            # Sem arquivos, nada mais pode ser verificado
            for name in ["env_vars", "jobs_parse", "auth_structure",
                         "auth_health", "db_connectivity", "api_reachability"]:
                self._results.append(CheckResult(
                    name=name, passed=False, detail="Pulado (env_files falhou)", skipped=True
                ))
            return self._results

        # --- Carrega env do tenant ---
        self._load_tenant_env()

        # --- Check 2: Variáveis ---
        r = self.check_env_vars()
        self._results.append(r)

        env_vars_ok = r.passed

        # --- Check 3: Parse jobs ---
        r = self.check_jobs_parse()
        self._results.append(r)

        jobs_parse_ok = r.passed

        # --- Check 4: Auth structure ---
        if jobs_parse_ok:
            r = self.check_auth_structure()
            self._results.append(r)
        else:
            self._results.append(CheckResult(
                name="auth_structure", passed=False,
                detail="Pulado (jobs_parse falhou)", skipped=True
            ))

        # --- Check 5: Auth health ---
        if jobs_parse_ok:
            r = self.check_auth_health()
            self._results.append(r)
        else:
            self._results.append(CheckResult(
                name="auth_health", passed=False,
                detail="Pulado (jobs_parse falhou)", skipped=True
            ))

        # --- Check 6: DB connectivity ---
        if env_vars_ok:
            r = self.check_db_connectivity()
            self._results.append(r)
        else:
            self._results.append(CheckResult(
                name="db_connectivity", passed=False,
                detail="Pulado (env_vars falhou)", skipped=True
            ))

        # --- Check 7: API reachability ---
        if env_vars_ok:
            r = self.check_api_reachability()
            self._results.append(r)
        else:
            self._results.append(CheckResult(
                name="api_reachability", passed=False,
                detail="Pulado (env_vars falhou)", skipped=True
            ))

        return self._results

    def _load_tenant_env(self):
        """
        Carrega o .env do tenant no ambiente atual.

        Usa load_dotenv com override=True para garantir que as variáveis
        do tenant estejam disponíveis para os checks subsequentes.
        """
        from dotenv import load_dotenv

        if self.env_path.exists():
            load_dotenv(dotenv_path=self.env_path, override=True)
            self._env_loaded = True
            log.debug(f"Env do tenant '{self.tenant_id}' carregado: {self.env_path}")

    def _has_api_jobs(self) -> bool:
        """
        Verifica se há jobs do tipo 'api' no módulo jobs.py.

        Faz um parse leve (lê o arquivo como texto) sem importar o módulo.
        Usado pelo check_env_vars para decidir se API_BASE_URL é obrigatória.
        """
        if not self.jobs_path.exists():
            return False

        try:
            content = self.jobs_path.read_text(encoding="utf-8")
            return "type=\"api\"" in content or "type='api'" in content
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Relatório
    # ------------------------------------------------------------------

    def print_report(self, results: Optional[List[CheckResult]] = None) -> bool:
        """
        Imprime o relatório formatado dos resultados de validação.

        Args:
            results: Lista de CheckResult. Se None, usa self._results.

        Returns:
            True se todos os checks passaram, False caso contrário.
        """
        if results is None:
            results = self._results

        if not results:
            log.warning("Nenhum resultado de validação para imprimir.")
            return False

        print(f"\n🔍 DataMat Validate — {self.tenant_id}")
        print("=" * 60)

        for r in results:
            if r.skipped:
                icon = "⏭️ "
                label = "SKIP"
            elif r.passed:
                icon = "✅"
                label = "PASS"
            else:
                icon = "❌"
                label = "FAIL"

            print(f"  [{label}] {r.name:<20} {r.detail}")

        print("=" * 60)

        passed = sum(1 for r in results if r.passed)
        total = len(results)
        skipped = sum(1 for r in results if r.skipped)
        failed = sum(1 for r in results if not r.passed and not r.skipped)

        if failed == 0:
            print(f"✅ Todos os checks passaram ({passed}/{total})")
            return True
        else:
            print(f"❌ {failed} check(s) falharam, {skipped} pulados ({passed}/{total} passaram)")
            return False
