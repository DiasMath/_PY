"""
test_powerbi_unit.py — Testes unitários para os módulos Power BI.

Cobre: dax_injector (process_measure_templates, find_target_table,
       apply_idempotent_logic, load_configs, create_backup, save_model)
       dax_extractor (PowerBIMeasureExtractor.execute).
"""
import os
import json
import pytest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, mock_open

from core.powerbi.dax_injector import PowerBIModelModifier
from core.powerbi.dax_extractor import PowerBIMeasureExtractor


# ============================================================================
# 1. process_measure_templates — Pure function
# ============================================================================
class TestProcessMeasureTemplates:
    """Testes da substituição de placeholders em medidas DAX."""

    def _make_modifier(self):
        return PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")

    def test_simple_substitution(self):
        """$parametro → valor."""
        modifier = self._make_modifier()
        medidas = [{"name": "Test", "expression": "SUM($tabela[col])"}]
        params = {"tabela": "Vendas"}

        result = modifier.process_measure_templates(medidas, params)

        assert result[0]["expression"] == "SUM(Vendas[col])"

    def test_list_expression_joined(self):
        """Campo que é lista → join com \\n."""
        modifier = self._make_modifier()
        medidas = [{"name": "Test", "expression": ["LINE1", "LINE2"]}]
        params = {}

        result = modifier.process_measure_templates(medidas, params)

        assert result[0]["expression"] == "LINE1\nLINE2"

    def test_no_placeholders_passthrough(self):
        """Sem placeholders → pass-through."""
        modifier = self._make_modifier()
        medidas = [{"name": "Test", "expression": "SUM(Table[Col])"}]
        params = {"unused": "value"}

        result = modifier.process_measure_templates(medidas, params)

        assert result[0]["expression"] == "SUM(Table[Col])"


# ============================================================================
# 2. find_target_table
# ============================================================================
class TestFindTargetTable:
    """Testes da busca de tabela no model dict."""

    def _make_modifier(self):
        return PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")

    def test_table_found(self):
        """Tabela existe → retorna dict da tabela."""
        modifier = self._make_modifier()
        model = {"model": {"tables": [{"name": "Sales"}, {"name": "Products"}]}}

        result = modifier.find_target_table(model, "Sales")

        assert result["name"] == "Sales"
        assert "measures" in result

    def test_table_not_found(self):
        """Tabela não existe → None."""
        modifier = self._make_modifier()
        model = {"model": {"tables": [{"name": "Sales"}]}}

        result = modifier.find_target_table(model, "NonExistent")

        assert result is None

    def test_no_model_key(self):
        """Dict sem 'model' → None."""
        modifier = self._make_modifier()

        result = modifier.find_target_table({}, "Sales")

        assert result is None


# ============================================================================
# 3. apply_idempotent_logic
# ============================================================================
class TestApplyIdempotentLogic:
    """Testes da lógica INSERT/UPDATE/SKIP para medidas."""

    def _make_modifier(self):
        return PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")

    def test_new_measure_inserted(self):
        """Medida nova → insert."""
        modifier = self._make_modifier()
        target = {"measures": []}
        new = [{"name": "NewMeasure", "expression": "1+1"}]

        inserts, skips, updates = modifier.apply_idempotent_logic(new, target)

        assert inserts == 1
        assert skips == 0
        assert updates == 0
        assert len(target["measures"]) == 1

    def test_identical_measure_skipped(self):
        """Medida idêntica → skip."""
        modifier = self._make_modifier()
        target = {"measures": [{"name": "M1", "expression": "1+1"}]}
        new = [{"name": "M1", "expression": "1+1"}]

        inserts, skips, updates = modifier.apply_idempotent_logic(new, target)

        assert inserts == 0
        assert skips == 1
        assert updates == 0

    def test_different_measure_updated(self):
        """Medida diferente → update."""
        modifier = self._make_modifier()
        target = {"measures": [{"name": "M1", "expression": "old"}]}
        new = [{"name": "M1", "expression": "new"}]

        inserts, skips, updates = modifier.apply_idempotent_logic(new, target)

        assert inserts == 0
        assert skips == 0
        assert updates == 1
        assert target["measures"][0]["expression"] == "new"

    def test_hidden_field_change_triggers_update(self):
        """isHidden diferente → update."""
        modifier = self._make_modifier()
        target = {"measures": [{"name": "M1", "isHidden": False}]}
        new = [{"name": "M1", "isHidden": True}]

        inserts, skips, updates = modifier.apply_idempotent_logic(new, target)

        assert updates == 1

    def test_list_normalized_for_comparison(self):
        """Lista normalizada para comparação (join com \\n)."""
        modifier = self._make_modifier()
        target = {"measures": [{"name": "M1", "expression": "A\nB"}]}
        new = [{"name": "M1", "expression": ["A", "B"]}]

        inserts, skips, updates = modifier.apply_idempotent_logic(new, target)

        assert skips == 1  # Idêntico após normalização


# ============================================================================
# 4. load_configs
# ============================================================================
class TestLoadConfigs:
    """Testes do carregamento de configurações do cliente."""

    def test_full_load(self):
        """Config completo → retorna (medidas, config)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Cria config.json do cliente
            cliente_dir = Path(tmpdir) / "client"
            cliente_dir.mkdir()
            config = {
                "cliente": "TEST",
                "tabela_destino": "Measures",
                "parametros": {"p1": "v1"}
            }
            config_path = cliente_dir / "config.json"
            config_path.write_text(json.dumps(config))

            # Cria template de medidas
            medidas_dir = Path(tmpdir) / "templates"
            medidas_dir.mkdir()
            medidas_file = medidas_dir / "base.json"
            medidas_file.write_text(json.dumps([{"name": "M1", "expression": "1"}]))

            modifier = PowerBIModelModifier(
                medidas_path=str(medidas_dir),
                cliente_config_path=str(config_path)
            )

            # Mock ROOT_DIR para o path do powerbi do cliente
            with patch("core.powerbi.dax_injector.ROOT_DIR", Path(tmpdir)):
                medidas, cfg = modifier.load_configs()

            assert len(medidas) == 1
            assert cfg["cliente"] == "TEST"

    def test_ignorar_template_base(self):
        """ignorar_template_base=True → medidas_base vazia."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cliente_dir = Path(tmpdir) / "client"
            cliente_dir.mkdir()
            config = {
                "cliente": "TEST",
                "tabela_destino": "Measures",
                "ignorar_template_base": True,
                "parametros": {}
            }
            config_path = cliente_dir / "config.json"
            config_path.write_text(json.dumps(config))

            modifier = PowerBIModelModifier(
                medidas_path="/nonexistent",
                cliente_config_path=str(config_path)
            )

            with patch("core.powerbi.dax_injector.ROOT_DIR", Path(tmpdir)):
                medidas, cfg = modifier.load_configs()

            assert len(medidas) == 0

    def test_missing_name_raises(self):
        """Medida sem 'name' → ValueError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cliente_dir = Path(tmpdir) / "client"
            cliente_dir.mkdir()
            config = {
                "cliente": "TEST",
                "tabela_destino": "Measures",
                "parametros": {}
            }
            config_path = cliente_dir / "config.json"
            config_path.write_text(json.dumps(config))

            modifier = PowerBIModelModifier(
                medidas_path="/nonexistent",
                cliente_config_path=str(config_path)
            )

            with patch("core.powerbi.dax_injector.ROOT_DIR", Path(tmpdir)):
                with patch.object(modifier, "_carregar_todas_medidas_da_pasta", return_value=[{"no_name": True}]):
                    with pytest.raises(ValueError, match="name"):
                        modifier.load_configs()

    def test_missing_config_raises(self):
        """Arquivo de config não existe → FileNotFoundError."""
        modifier = PowerBIModelModifier(
            medidas_path="/fake",
            cliente_config_path="/nonexistent/config.json"
        )

        with pytest.raises(FileNotFoundError):
            modifier.load_configs()


# ============================================================================
# 5. save_model
# ============================================================================
class TestSaveModel:
    """Testes do save_model()."""

    def test_saves_json(self):
        """Salva dict como JSON no bim_path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bim_path = Path(tmpdir) / "model.bim"
            modifier = PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")
            modifier.bim_path = bim_path

            model = {"model": {"tables": []}}
            modifier.save_model(model)

            assert bim_path.exists()
            with open(bim_path) as f:
                saved = json.load(f)
            assert saved == model


# ============================================================================
# 6. create_backup
# ============================================================================
class TestCreateBackup:
    """Testes do create_backup()."""

    def test_creates_backup_file(self):
        """Cria arquivo de backup com timestamp."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bim_path = Path(tmpdir) / "model.bim"
            bim_path.write_text('{"test": true}')

            modifier = PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")
            modifier.bim_path = bim_path

            modifier.create_backup()

            backups = list(Path(tmpdir).glob("model.bim.backup_*"))
            assert len(backups) == 1

    def test_prunes_old_backups(self):
        """Remove backups antigos quando > 5."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bim_path = Path(tmpdir) / "model.bim"
            bim_path.write_text('{"test": true}')

            # Cria 7 backups fictícios
            for i in range(7):
                backup = Path(tmpdir) / f"model.bim.backup_2024010{i}_120000"
                backup.write_text("old")

            modifier = PowerBIModelModifier(medidas_path="/fake", cliente_config_path="/fake")
            modifier.bim_path = bim_path

            modifier.create_backup()

            backups = list(Path(tmpdir).glob("model.bim.backup_*"))
            assert len(backups) == 5  # 5 mais recentes preservados


# ============================================================================
# 7. PowerBIMeasureExtractor
# ============================================================================
class TestDaxExtractor:
    """Testes do extrator de medidas DAX."""

    def test_execute_creates_json(self):
        """Execute cria measures_custom.json a partir do Model.bim."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)

            # Cria config.json
            config = {
                "cliente": "TEST",
                "tabela_destino": "Measures"
            }
            config_path = tmpdir / "config.json"
            config_path.write_text(json.dumps(config))

            # Cria Model.bim
            model = {
                "model": {
                    "tables": [{
                        "name": "Measures",
                        "measures": [
                            {"name": "M1", "expression": "1+1"},
                            {"name": "M2", "expression": "2+2"}
                        ]
                    }]
                }
            }
            bim_path = tmpdir / "Model.bim"
            bim_path.write_text(json.dumps(model))

            # Cria o diretorio powerbi do tenant
            powerbi_dir = tmpdir / "tenants" / "TEST" / "powerbi"
            powerbi_dir.mkdir(parents=True)

            extractor = PowerBIMeasureExtractor(str(config_path))

            with patch("core.powerbi.dax_extractor.ROOT_DIR", tmpdir):
                with patch("core.powerbi.dax_extractor.load_tenant_env"):
                    with patch.dict(os.environ, {"MODEL_BIM_PATH": str(bim_path)}):
                        result = extractor.execute()

            assert result is True
            output = powerbi_dir / "measures_custom.json"
            assert output.exists()

    def test_identical_file_skips(self):
        """Arquivo idêntico → skip (idempotência)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)

            config = {"cliente": "TEST", "tabela_destino": "Measures"}
            config_path = tmpdir / "config.json"
            config_path.write_text(json.dumps(config))

            medidas = [{"name": "M1", "expression": "1+1"}]
            model = {"model": {"tables": [{"name": "Measures", "measures": medidas}]}}
            bim_path = tmpdir / "Model.bim"
            bim_path.write_text(json.dumps(model))

            # Cria o output dir e arquivo existente
            output_dir = tmpdir / "tenants" / "TEST" / "powerbi"
            output_dir.mkdir(parents=True)
            output_file = output_dir / "measures_custom.json"
            original_content = json.dumps(medidas, indent=2)
            output_file.write_text(original_content)

            extractor = PowerBIMeasureExtractor(str(config_path))

            with patch("core.powerbi.dax_extractor.ROOT_DIR", tmpdir):
                with patch("core.powerbi.dax_extractor.load_tenant_env"):
                    with patch.dict(os.environ, {"MODEL_BIM_PATH": str(bim_path)}):
                        result = extractor.execute()

            assert result is True
            # Arquivo não foi reescrito (idempotente)
            assert output_file.read_text() == original_content
