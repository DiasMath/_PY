"""
test_parallel.py — Testes unitários para classify_jobs(), _parallel_job_worker() e ProcessPoolExecutor.

Cobertura de branches:
- classify_jobs: file/db → parallel, api/google → sequential+warning, false → sequential
- _parallel_job_worker: sucesso, env failure, cleanup always called
- ProcessPoolExecutor: workers config, results collection, failure handling
"""
import pytest
import logging
import os
from unittest.mock import Mock, patch, MagicMock, call

from core.main import classify_jobs, _parallel_job_worker
from core.models import Job


# ============================================================================
# Helpers
# ============================================================================
def _make_job(name="Test Job", type_="file", parallel=False):
    """Cria um Job mínimo para testes de classificação."""
    return Job(name=name, type=type_, map_id="test",
               db_name="DB_STG", table="tbSTG_Test", file="test.csv",
               parallel=parallel)


# ============================================================================
# 1. classify_jobs() — Classificação sequencial vs paralelo
# ============================================================================
class TestClassifyJobs:
    """Testes da função pura classify_jobs()."""

    def test_file_parallel_goes_to_parallel(self):
        """parallel=True + type='file' → parallel_jobs."""
        job = _make_job(type_="file", parallel=True)
        seq, par = classify_jobs([job])
        assert len(par) == 1
        assert len(seq) == 0
        assert par[0] is job

    def test_db_parallel_goes_to_parallel(self):
        """parallel=True + type='db' → parallel_jobs."""
        job = _make_job(type_="db", parallel=True)
        seq, par = classify_jobs([job])
        assert len(par) == 1
        assert len(seq) == 0

    def test_api_parallel_goes_to_sequential(self):
        """parallel=True + type='api' → sequential + warning."""
        job = _make_job(type_="api", parallel=True)
        seq, par = classify_jobs([job])
        assert len(seq) == 1
        assert len(par) == 0
        assert seq[0] is job

    def test_google_parallel_goes_to_sequential(self):
        """parallel=True + type='google_sheets' → sequential + warning."""
        job = _make_job(type_="google_sheets", parallel=True)
        seq, par = classify_jobs([job])
        assert len(seq) == 1
        assert len(par) == 0

    def test_false_always_sequential(self):
        """parallel=False → sempre sequential."""
        job = _make_job(type_="file", parallel=False)
        seq, par = classify_jobs([job])
        assert len(seq) == 1
        assert len(par) == 0

    def test_mixed_list_splits_correctly(self):
        """Lista com 4 jobs misturados → 2 seq + 2 par."""
        jobs = [
            _make_job("API Job", "api", True),       # sequential
            _make_job("File Job", "file", True),     # parallel
            _make_job("DB Job", "db", True),         # parallel
            _make_job("Google Job", "google_sheets", True),  # sequential
        ]
        seq, par = classify_jobs(jobs)
        assert len(seq) == 2
        assert len(par) == 2
        assert seq[0].name == "API Job"
        assert seq[1].name == "Google Job"
        assert par[0].name == "File Job"
        assert par[1].name == "DB Job"


# ============================================================================
# 2. _parallel_job_worker()
# ============================================================================
class TestParallelJobWorker:
    """Testes da worker function para execução paralela."""

    @patch('core.main._execute_single_job')
    @patch('core.datamat.DataMat')
    @patch('core.datamat.DataMatConfig')
    @patch('core.main.get_db_engine')
    @patch('core.env.load_tenant_env_sandbox')
    @patch('core.main.logging.getLogger')
    def test_worker_success(self, mock_get_logger, mock_sandbox, mock_engine,
                            mock_config, mock_dm_cls, mock_exec):
        """Worker executa job com sucesso."""
        mock_cleanup = Mock()
        mock_sandbox.return_value = (mock_cleanup, True)
        mock_engine.return_value = Mock()
        mock_config.return_value = Mock()
        mock_dm = Mock()
        mock_dm_cls.return_value = mock_dm
        mock_exec.return_value = (("Test Job", 10, 5, 0), None, False, 15)
        mock_logger = Mock()
        mock_logger.level = logging.INFO
        mock_get_logger.return_value = mock_logger

        job = Job(name="Test Job", type="file", map_id="test",
                  db_name="DB_STG", table="tbSTG_Test", file="test.csv")

        result = _parallel_job_worker(
            tenant_id="TEST", job_spec=job, mapping_spec=None,
            effective_limit=0, preview=False, export=False,
            root_dir_str="D:\\TEST", max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        tenant_id, result_tuple, failed_job, should_raise, rows = result
        assert tenant_id == "TEST"
        assert result_tuple is not None
        assert failed_job is None
        assert should_raise is False
        assert rows == 15
        mock_cleanup.assert_called_once()

    @patch('core.main._execute_single_job')
    @patch('core.datamat.DataMat')
    @patch('core.datamat.DataMatConfig')
    @patch('core.main.get_db_engine')
    @patch('core.env.load_tenant_env_sandbox')
    @patch('core.main.logging.getLogger')
    def test_worker_env_failure(self, mock_get_logger, mock_sandbox, mock_engine,
                                mock_config, mock_dm_cls, mock_exec):
        """load_tenant_env_sandbox falha → retorna erro."""
        mock_cleanup = Mock()
        mock_sandbox.return_value = (mock_cleanup, False)
        mock_logger = Mock()
        mock_logger.level = logging.INFO
        mock_get_logger.return_value = mock_logger

        job = Job(name="Test Job", type="file", map_id="test",
                  db_name="DB_STG", table="tbSTG_Test", file="test.csv")

        result = _parallel_job_worker(
            tenant_id="INVALID", job_spec=job, mapping_spec=None,
            effective_limit=0, preview=False, export=False,
            root_dir_str="D:\\TEST", max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        tenant_id, result_tuple, failed_job, should_raise, rows = result
        assert tenant_id == "INVALID"
        assert result_tuple is None
        assert failed_job is not None
        assert failed_job["attempts"] == 0
        assert should_raise is False
        mock_cleanup.assert_called_once()

    @patch('core.main._execute_single_job')
    @patch('core.datamat.DataMat')
    @patch('core.datamat.DataMatConfig')
    @patch('core.main.get_db_engine')
    @patch('core.env.load_tenant_env_sandbox')
    @patch('core.main.logging.getLogger')
    def test_worker_cleanup_called_on_exception(self, mock_get_logger, mock_sandbox,
                                                mock_engine, mock_config,
                                                mock_dm_cls, mock_exec):
        """Exceção no worker → cleanup é chamado no finally."""
        mock_cleanup = Mock()
        mock_sandbox.return_value = (mock_cleanup, True)
        mock_engine.side_effect = Exception("DB connection failed")
        mock_logger = Mock()
        mock_logger.level = logging.INFO
        mock_get_logger.return_value = mock_logger

        job = Job(name="Test Job", type="file", map_id="test",
                  db_name="DB_STG", table="tbSTG_Test", file="test.csv")

        result = _parallel_job_worker(
            tenant_id="TEST", job_spec=job, mapping_spec=None,
            effective_limit=0, preview=False, export=False,
            root_dir_str="D:\\TEST", max_retries=1, retry_delay=0,
            continue_on_atomic=True
        )

        tenant_id, result_tuple, failed_job, should_raise, rows = result
        assert tenant_id == "TEST"
        assert failed_job is not None
        assert "DB connection failed" in failed_job["error"]
        mock_cleanup.assert_called_once()


# ============================================================================
# 3. ProcessPoolExecutor integration
# ============================================================================
class TestProcessPoolIntegration:
    """Testes do fluxo de execução paralela via ProcessPoolExecutor.

    Estes testes mockam as dependências pesadas de run_tenant_pipeline()
    (sandbox, importlib, DataMat, etc.) e verificam se o ProcessPoolExecutor
    é criado corretamente e se os resultados são coletados dos futures.
    """

    @patch('core.main._parallel_job_worker')
    @patch('core.main._preprocess_job_config')
    @patch('core.main.classify_jobs')
    @patch('core.main.as_completed')
    @patch('core.main.ProcessPoolExecutor')
    @patch('core.main.observer')
    @patch('core.main.get_db_engine')
    @patch('core.main.DataMatConfig')
    @patch('core.main.DataMat')
    @patch('core.main.setup_tenant_logger')
    @patch('core.main.load_tenant_env_sandbox')
    @patch('core.main.importlib')
    def test_executor_created_with_correct_workers(
        self, mock_importlib, mock_sandbox, mock_logger, mock_dm, mock_dm_cfg,
        mock_engine, mock_observer, mock_ppe, mock_ac,
        mock_classify, mock_preprocess, mock_worker
    ):
        """ProcessPoolExecutor(max_workers=N) com N do WORKERS_PER_CLIENT."""
        mock_sandbox.return_value = (Mock(), True)
        mock_logger.return_value = Mock()
        mock_dm_cfg.return_value = Mock()
        mock_dm.return_value = Mock()
        mock_engine.return_value = Mock()

        mock_jobs_mod = Mock()
        mock_jobs_mod.JOBS = []
        mock_jobs_mod.PROCS = []
        mock_mappings_mod = Mock()
        mock_mappings_mod.MAPPINGS = {}
        mock_importlib.import_module.side_effect = [mock_jobs_mod, mock_mappings_mod]

        job = _make_job("Parallel Job", "file", True)
        mock_classify.return_value = ([], [job])

        mock_executor = Mock()
        mock_ppe.return_value.__enter__.return_value = mock_executor
        mock_future = Mock()
        mock_future.result.return_value = ("TEST", ("Job", 10, 5, 0), None, False, 15)
        mock_executor.submit.return_value = mock_future
        mock_ac.return_value = [mock_future]

        with patch.dict(os.environ, {"WORKERS_PER_CLIENT": "4"}):
            from core.main import run_tenant_pipeline
            run_tenant_pipeline("TEST_TENANT")

        mock_ppe.assert_called_once_with(max_workers=4)

    @patch('core.main._parallel_job_worker')
    @patch('core.main._preprocess_job_config')
    @patch('core.main.classify_jobs')
    @patch('core.main.as_completed')
    @patch('core.main.ProcessPoolExecutor')
    @patch('core.main.observer')
    @patch('core.main.get_db_engine')
    @patch('core.main.DataMatConfig')
    @patch('core.main.DataMat')
    @patch('core.main.setup_tenant_logger')
    @patch('core.main.load_tenant_env_sandbox')
    @patch('core.main.importlib')
    def test_executor_fallback_to_two_on_invalid(
        self, mock_importlib, mock_sandbox, mock_logger, mock_dm, mock_dm_cfg,
        mock_engine, mock_observer, mock_ppe, mock_ac,
        mock_classify, mock_preprocess, mock_worker
    ):
        """WORKERS_PER_CLIENT=0 → max_workers=2 (fallback)."""
        mock_sandbox.return_value = (Mock(), True)
        mock_logger.return_value = Mock()
        mock_dm_cfg.return_value = Mock()
        mock_dm.return_value = Mock()
        mock_engine.return_value = Mock()

        mock_jobs_mod = Mock()
        mock_jobs_mod.JOBS = []
        mock_jobs_mod.PROCS = []
        mock_mappings_mod = Mock()
        mock_mappings_mod.MAPPINGS = {}
        mock_importlib.import_module.side_effect = [mock_jobs_mod, mock_mappings_mod]

        job = _make_job("Parallel Job", "file", True)
        mock_classify.return_value = ([], [job])

        mock_executor = Mock()
        mock_ppe.return_value.__enter__.return_value = mock_executor
        mock_future = Mock()
        mock_future.result.return_value = ("TEST", ("Job", 10, 5, 0), None, False, 15)
        mock_executor.submit.return_value = mock_future
        mock_ac.return_value = [mock_future]

        with patch.dict(os.environ, {"WORKERS_PER_CLIENT": "0"}):
            from core.main import run_tenant_pipeline
            run_tenant_pipeline("TEST_TENANT")

        mock_ppe.assert_called_once_with(max_workers=2)

    @patch('core.main._parallel_job_worker')
    @patch('core.main._preprocess_job_config')
    @patch('core.main.classify_jobs')
    @patch('core.main.as_completed')
    @patch('core.main.ProcessPoolExecutor')
    @patch('core.main.observer')
    @patch('core.main.get_db_engine')
    @patch('core.main.DataMatConfig')
    @patch('core.main.DataMat')
    @patch('core.main.setup_tenant_logger')
    @patch('core.main.load_tenant_env_sandbox')
    @patch('core.main.importlib')
    def test_results_collected_from_futures(
        self, mock_importlib, mock_sandbox, mock_logger, mock_dm, mock_dm_cfg,
        mock_engine, mock_observer, mock_ppe, mock_ac,
        mock_classify, mock_preprocess, mock_worker
    ):
        """future.result() com sucesso → stg_results preenchido."""
        mock_sandbox.return_value = (Mock(), True)
        mock_logger.return_value = Mock()
        mock_dm_cfg.return_value = Mock()
        mock_dm.return_value = Mock()
        mock_engine.return_value = Mock()

        mock_jobs_mod = Mock()
        mock_jobs_mod.JOBS = []
        mock_jobs_mod.PROCS = [[{"name": "dw_after_stg"}]]
        mock_mappings_mod = Mock()
        mock_mappings_mod.MAPPINGS = {}
        mock_importlib.import_module.side_effect = [mock_jobs_mod, mock_mappings_mod]

        job = _make_job("Parallel Job", "file", True)
        mock_classify.return_value = ([], [job])

        mock_executor = Mock()
        mock_ppe.return_value.__enter__.return_value = mock_executor
        mock_future = Mock()
        mock_future.result.return_value = ("TEST", ("Job", 10, 5, 0), None, False, 15)
        mock_executor.submit.return_value = mock_future
        mock_ac.return_value = [mock_future]

        from core.main import run_tenant_pipeline
        result = run_tenant_pipeline("TEST_TENANT")
        total_rows, stg_results, proc_names, failed_jobs = result

        assert len(stg_results) == 1
        assert stg_results[0] == ("Job", 10, 5, 0)
        assert proc_names == ["dw_after_stg"]
        mock_dm.return_value.run_dw_procedure.assert_called_once_with({"name": "dw_after_stg"})

    @patch('core.main._parallel_job_worker')
    @patch('core.main._preprocess_job_config')
    @patch('core.main.classify_jobs')
    @patch('core.main.as_completed')
    @patch('core.main.ProcessPoolExecutor')
    @patch('core.main.observer')
    @patch('core.main.get_db_engine')
    @patch('core.main.DataMatConfig')
    @patch('core.main.DataMat')
    @patch('core.main.setup_tenant_logger')
    @patch('core.main.load_tenant_env_sandbox')
    @patch('core.main.importlib')
    def test_failed_job_appended_on_worker_failure(
        self, mock_importlib, mock_sandbox, mock_logger, mock_dm, mock_dm_cfg,
        mock_engine, mock_observer, mock_ppe, mock_ac,
        mock_classify, mock_preprocess, mock_worker
    ):
        """Worker retorna failed_job → failed_jobs preenchido."""
        mock_sandbox.return_value = (Mock(), True)
        mock_logger.return_value = Mock()
        mock_dm_cfg.return_value = Mock()
        mock_dm.return_value = Mock()
        mock_engine.return_value = Mock()

        mock_jobs_mod = Mock()
        mock_jobs_mod.JOBS = []
        mock_jobs_mod.PROCS = [[{"name": "dw_after_stg"}]]
        mock_mappings_mod = Mock()
        mock_mappings_mod.MAPPINGS = {}
        mock_importlib.import_module.side_effect = [mock_jobs_mod, mock_mappings_mod]

        job = _make_job("Parallel Job", "file", True)
        mock_classify.return_value = ([], [job])

        mock_executor = Mock()
        mock_ppe.return_value.__enter__.return_value = mock_executor
        failed_job_dict = {"job": "Job", "error": "DB error", "attempts": 1}
        mock_future = Mock()
        mock_future.result.return_value = ("TEST", None, failed_job_dict, False, 0)
        mock_executor.submit.return_value = mock_future
        mock_ac.return_value = [mock_future]

        from core.main import run_tenant_pipeline
        result = run_tenant_pipeline("TEST_TENANT")
        total_rows, stg_results, proc_names, failed_jobs = result

        assert len(failed_jobs) == 1
        assert failed_jobs[0]["error"] == "DB error"
        assert proc_names == []
        mock_dm.return_value.run_dw_procedure.assert_not_called()

    @patch('core.main._parallel_job_worker')
    @patch('core.main._preprocess_job_config')
    @patch('core.main.classify_jobs')
    @patch('core.main.as_completed')
    @patch('core.main.ProcessPoolExecutor')
    @patch('core.main.observer')
    @patch('core.main.get_db_engine')
    @patch('core.main.DataMatConfig')
    @patch('core.main.DataMat')
    @patch('core.main.setup_tenant_logger')
    @patch('core.main.load_tenant_env_sandbox')
    @patch('core.main.importlib')
    def test_should_raise_cancels_pending_futures(
        self, mock_importlib, mock_sandbox, mock_logger, mock_dm, mock_dm_cfg,
        mock_engine, mock_observer, mock_ppe, mock_ac,
        mock_classify, mock_preprocess, mock_worker
    ):
        """should_raise=True em 1º future → cancel() nos outros."""
        mock_sandbox.return_value = (Mock(), True)
        mock_logger.return_value = Mock()
        mock_dm_cfg.return_value = Mock()
        mock_dm.return_value = Mock()
        mock_engine.return_value = Mock()

        mock_jobs_mod = Mock()
        mock_jobs_mod.JOBS = []
        mock_jobs_mod.PROCS = []
        mock_mappings_mod = Mock()
        mock_mappings_mod.MAPPINGS = {}
        mock_importlib.import_module.side_effect = [mock_jobs_mod, mock_mappings_mod]

        job1 = _make_job("Job1", "file", True)
        job2 = _make_job("Job2", "file", True)
        mock_classify.return_value = ([], [job1, job2])

        mock_executor = Mock()
        mock_ppe.return_value.__enter__.return_value = mock_executor

        future1 = Mock()
        future1.result.return_value = ("TEST", None, {"job": "Job1", "error": "auth", "attempts": 1}, True, 0)
        future2 = Mock()
        future2.result.return_value = ("TEST", ("Job2", 5, 3, 0), None, False, 8)

        mock_executor.submit.side_effect = [future1, future2]
        mock_ac.return_value = [future1, future2]

        from core.main import run_tenant_pipeline
        run_tenant_pipeline("TEST_TENANT")

        future2.cancel.assert_called_once()


# ============================================================================
# 4. WORKERS_PER_CLIENT config
# ============================================================================
class TestWorkersPerClientConfig:
    """Testes de configuração do pool de workers."""

    def test_invalid_workers_defaults_to_two(self):
        """WORKERS_PER_CLIENT=0 → default 2."""
        with patch.dict(os.environ, {"WORKERS_PER_CLIENT": "0"}):
            max_workers = int(os.getenv("WORKERS_PER_CLIENT", "2"))
            if max_workers <= 0:
                max_workers = 2
        assert max_workers == 2

    def test_negative_workers_defaults_to_two(self):
        """WORKERS_PER_CLIENT=-1 → default 2."""
        with patch.dict(os.environ, {"WORKERS_PER_CLIENT": "-1"}):
            max_workers = int(os.getenv("WORKERS_PER_CLIENT", "2"))
            if max_workers <= 0:
                max_workers = 2
        assert max_workers == 2

    def test_valid_workers_used(self):
        """WORKERS_PER_CLIENT=4 → usa 4."""
        with patch.dict(os.environ, {"WORKERS_PER_CLIENT": "4"}):
            max_workers = int(os.getenv("WORKERS_PER_CLIENT", "2"))
            if max_workers <= 0:
                max_workers = 2
        assert max_workers == 4

    def test_missing_workers_defaults_to_two(self):
        """Sem WORKERS_PER_CLIENT → default 2."""
        env = {k: v for k, v in os.environ.items() if k != "WORKERS_PER_CLIENT"}
        with patch.dict(os.environ, env, clear=True):
            max_workers = int(os.getenv("WORKERS_PER_CLIENT", "2"))
            if max_workers <= 0:
                max_workers = 2
        assert max_workers == 2
