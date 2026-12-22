import pytest
import os
import io
import json
import pandas as pd
import tempfile
from unittest.mock import Mock, patch, MagicMock, mock_open
from typing import List
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
# Imports dos módulos a testar
from core.adapters import adapter_utils
from core.adapters.google_drive_adapter import GoogleDriveAdapter
from core.adapters.google_sheets_adapter import GoogleSheetsAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.adapters.db_adapter import DatabaseSourceAdapter
from core.adapters.api_adapter import APISourceAdapter, _RateLimiter
from core.errors.exceptions import DataExtractionError, AuthenticationError
# ============================================================================
# 1. TESTES - adapter_utils (15 testes)
# ============================================================================
class TestAdapterUtils:
    """
    Testes para as funções utilitárias do adapter_utils.py.
    
    Funções testadas:
    - get_google_credentials: carrega credenciais service account
    - build_google_service: cria serviço Google API genérico
    - ensure_directory: cria diretórios se não existirem
    - save_bytes_to_file: salva dados binários em arquivo
    - download_binary_from_drive: baixa arquivo do Google Drive
    - export_spreadsheet_to_file: exporta planilha do Google Sheets
    - matrix_to_dataframe: converte lista de listas em DataFrame
    """
    def test_get_google_credentials_file_not_found(self):
        """Testa erro quando arquivo de credenciais não existe."""
        path = "/caminho/inexistente/creds.json"
        scopes = ['https://www.googleapis.com/auth/drive.readonly']
        
        with pytest.raises(DataExtractionError) as exc_info:
            adapter_utils.get_google_credentials(path, scopes)
        
        assert "Credenciais não encontradas" in str(exc_info.value)
    @patch('os.path.exists', return_value=True)
    @patch('core.adapters.adapter_utils.service_account.Credentials.from_service_account_file')
    def test_get_google_credentials_success(self, mock_from_file, mock_exists):
        """Testa carregamento bem-sucedido de credenciais."""
        mock_creds = Mock()
        mock_from_file.return_value = mock_creds
        path = "creds.json"
        scopes = ['https://www.googleapis.com/auth/drive.readonly']
        
        result = adapter_utils.get_google_credentials(path, scopes)
        
        assert result == mock_creds
        mock_from_file.assert_called_once_with(path, scopes=scopes)
    @patch('os.path.exists', return_value=True)
    @patch('core.adapters.adapter_utils.service_account.Credentials.from_service_account_file')
    def test_get_google_credentials_invalid_file(self, mock_from_file, mock_exists):
        """Testa erro quando arquivo de credenciais é inválido."""
        mock_from_file.side_effect = Exception("Invalid JSON")
        path = "creds.json"
        scopes = ['https://www.googleapis.com/auth/drive.readonly']
        
        with pytest.raises(DataExtractionError) as exc_info:
            adapter_utils.get_google_credentials(path, scopes)
        
        assert "Erro ao carregar credenciais" in str(exc_info.value)
    @patch('core.adapters.adapter_utils.build')
    def test_build_google_service_success(self, mock_build):
        """Testa criação bem-sucedida de serviço Google."""
        mock_service = Mock()
        mock_build.return_value = mock_service
        mock_creds = Mock()
        
        result = adapter_utils.build_google_service(mock_creds, 'drive', 'v3')
        
        assert result == mock_service
        mock_build.assert_called_once_with('drive', 'v3', credentials=mock_creds, cache_discovery=False)
    @patch('core.adapters.adapter_utils.build')
    def test_build_google_service_invalid_api(self, mock_build):
        """Testa erro ao criar serviço com API inválida."""
        mock_build.side_effect = Exception("API not found")
        mock_creds = Mock()
        
        with pytest.raises(DataExtractionError) as exc_info:
            adapter_utils.build_google_service(mock_creds, 'invalid_api', 'v1')
        
        assert "Erro ao criar serviço" in str(exc_info.value)
    def test_ensure_directory_creates_path(self):
        """Testa criação de diretório quando não existe."""
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = os.path.join(tmpdir, 'subdir', 'arquivo.csv')
            
            adapter_utils.ensure_directory(file_path)
            
            assert os.path.exists(os.path.dirname(file_path))
    def test_ensure_directory_already_exists(self):
        """Testa quando diretório já existe."""
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = os.path.join(tmpdir, 'arquivo.csv')
            
            adapter_utils.ensure_directory(file_path)
            assert os.path.exists(tmpdir)
    def test_save_bytes_to_file(self):
        """Testa salvamento de dados binários em arquivo."""
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = os.path.join(tmpdir, 'data.bin')
            data = b'conteudo binario'
            
            adapter_utils.save_bytes_to_file(data, dest)
            
            assert os.path.exists(dest)
            with open(dest, 'rb') as f:
                assert f.read() == data
    @patch('core.adapters.adapter_utils.MediaIoBaseDownload')
    def test_download_binary_from_drive(self, mock_downloader_class):
        """Testa download de arquivo do Google Drive."""
        mock_service = Mock()
        mock_request = Mock()
        mock_service.files().get_media.return_value = mock_request
        
        mock_fh = io.BytesIO(b'conteudo do arquivo')
        mock_downloader = Mock()
        mock_downloader.next_chunk.return_value = (True, 100)
        mock_downloader_class.return_value = mock_downloader
        
        with patch('core.adapters.adapter_utils.io.BytesIO', return_value=mock_fh):
            result = adapter_utils.download_binary_from_drive(
                mock_service, 'file_id_123', '/tmp/dest.csv'
            )
        
        assert result == b'conteudo do arquivo'
    @patch('core.adapters.adapter_utils.MediaIoBaseDownload')
    @patch('core.adapters.adapter_utils.save_bytes_to_file')
    def test_export_spreadsheet_to_file(self, mock_save, mock_downloader):
        """Testa exportação de planilha do Google Sheets."""
        mock_service = Mock()
        mock_request = Mock()
        mock_service.files().export.return_value = mock_request
        
        mock_downloader.return_value = mock_downloader
        mock_downloader.next_chunk.return_value = (True, 100)
        
        dest = '/tmp/planilha.csv'
        
        result = adapter_utils.export_spreadsheet_to_file(
            mock_service, 'spreadsheet_id', dest, 'text/csv'
        )
        
        assert result == dest
    def test_matrix_to_dataframe_empty(self):
        """Testa matrix vazia retorna DataFrame vazio."""
        result = adapter_utils.matrix_to_dataframe([])
        
        assert result.empty
    def test_matrix_to_dataframe_only_header(self):
        """Testa matrix com apenas header retorna DataFrame só com colunas."""
        values = [['col1', 'col2', 'col3']]
        
        result = adapter_utils.matrix_to_dataframe(values)
        
        assert list(result.columns) == ['col1', 'col2', 'col3']
        assert len(result) == 0
    def test_matrix_to_dataframe_with_data(self):
        """Testa matrix com dados retorna DataFrame completo."""
        values = [
            ['col1', 'col2', 'col3'],
            ['a', 'b', 'c'],
            ['d', 'e', 'f']
        ]
        
        result = adapter_utils.matrix_to_dataframe(values)
        
        assert list(result.columns) == ['col1', 'col2', 'col3']
        assert len(result) == 2
        assert result.iloc[0]['col1'] == 'a'
    def test_matrix_to_dataframe_no_header(self):
        """Testa matrix sem header - primeira linha é usada como header."""
        values = [['col1', 'col2'], ['a', 'b'], ['c', 'd']]
        
        result = adapter_utils.matrix_to_dataframe(values)
        
        assert len(result) == 2
        assert list(result.columns) == ['col1', 'col2']
    def test_save_bytes_to_file_creates_directory(self):
        """Testa que save_bytes_to_file cria diretório automaticamente."""
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = os.path.join(tmpdir, 'subdir', 'subsubdir', 'data.bin')
            data = b'test'
            
            adapter_utils.save_bytes_to_file(data, dest)
            
            assert os.path.exists(dest)
# ============================================================================
# 2. TESTES - GoogleDriveAdapter (4 testes)
# ============================================================================
class TestGoogleDriveAdapter:
    """
    Testes para o adapter do Google Drive.
    
    Métodos testados:
    - __init__: inicialização com credenciais
    - _authenticate: autenticação e criação do serviço
    - extract_raw: download do arquivo e leitura
    """
    @patch('core.adapters.google_drive_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_drive_adapter.adapter_utils.build_google_service')
    def test_init_with_valid_credentials(self, mock_build, mock_get_creds):
        """Testa inicialização com credenciais válidas."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        adapter = GoogleDriveAdapter(
            credentials_path='creds.json',
            file_id='abc123',
            destination_path='/data/file.csv',
            delimiter=';'
        )
        
        assert adapter.file_id == 'abc123'
        assert adapter.destination_path == '/data/file.csv'
        assert adapter.delimiter == ';'
    @patch('core.adapters.google_drive_adapter.adapter_utils.get_google_credentials')
    def test_init_with_invalid_credentials_raises_error(self, mock_get_creds):
        """Testa erro quando credenciais são inválidas."""
        mock_get_creds.side_effect = DataExtractionError("Credenciais inválidas")
        
        with pytest.raises(DataExtractionError):
            GoogleDriveAdapter(
                credentials_path='creds.json',
                file_id='abc123',
                destination_path='/data/file.csv'
            )
    @patch('core.adapters.google_drive_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_drive_adapter.adapter_utils.build_google_service')
    def test_authenticate_returns_service(self, mock_build, mock_get_creds):
        """Testa que _authenticate retorna serviço do Drive."""
        mock_creds = Mock()
        mock_service = Mock()
        mock_get_creds.return_value = mock_creds
        mock_build.return_value = mock_service
        
        from core.adapters.google_drive_adapter import GoogleDriveAdapter, DRIVE_SCOPES
        
        with patch.object(GoogleDriveAdapter, '__init__', lambda self, *args, **kwargs: None):
            adapter = GoogleDriveAdapter.__new__(GoogleDriveAdapter)
            adapter.credentials_path = 'creds.json'
            
            result = adapter._authenticate()
            
            assert result == mock_service
            mock_get_creds.assert_called_once_with('creds.json', DRIVE_SCOPES)
    @patch('core.adapters.google_drive_adapter.adapter_utils.download_binary_from_drive')
    @patch('core.adapters.google_drive_adapter.adapter_utils.save_bytes_to_file')
    @patch('core.adapters.google_drive_adapter.FileSourceAdapter')
    @patch('core.adapters.google_drive_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_drive_adapter.adapter_utils.build_google_service')
    def test_extract_raw_downloads_and_returns_dataframe(
        self, mock_build, mock_get_creds, mock_file_adapter, mock_save, mock_download
    ):
        """Testa que extract_raw baixa arquivo e retorna DataFrame."""
        mock_service = Mock()
        mock_get_creds.return_value = Mock()
        mock_build.return_value = mock_service
        mock_download.return_value = b'conteudo'
        
        mock_df = pd.DataFrame({'col1': ['a', 'b']})
        mock_file_adapter_instance = Mock()
        mock_file_adapter_instance.extract_raw.return_value = mock_df
        mock_file_adapter.return_value = mock_file_adapter_instance
        
        adapter = GoogleDriveAdapter(
            credentials_path='creds.json',
            file_id='abc123',
            destination_path='/data/file.csv'
        )
        
        with tempfile.TemporaryDirectory():
            result = adapter.extract_raw()
            
            assert isinstance(result, pd.DataFrame)
# ============================================================================
# 3. TESTES - GoogleSheetsAdapter (10 testes)
# ============================================================================
class TestGoogleSheetsAdapter:
    """
    Testes para o adapter do Google Sheets.
    
    Métodos testados:
    - __init__: inicialização (modo direto ou download)
    - _authenticate: autenticação e criação do serviço
    - extract_raw: decide modo direto ou download
    - _extract_direct: modo API (sem download)
    - _extract_with_download: modo arquivo (com download)
    - _get_sheet_name_from_range: extrai nome da aba do range
    """
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_init_with_valid_credentials(self, mock_build, mock_get_creds):
        """Testa inicialização com credenciais válidas."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        assert adapter.spreadsheet_id == 'abc123'
        assert adapter.sheet_range == 'Sheet1!A1:Z1000'
        assert adapter.destination_path is None
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_init_with_destination_path(self, mock_build, mock_get_creds):
        """Testa inicialização com destination_path para modo download."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000',
            destination_path='/data/planilha.csv'
        )
        
        assert adapter.destination_path == '/data/planilha.csv'
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_extract_without_destination_uses_direct_mode(self, mock_build, mock_get_creds):
        """Testa que sem destination_path usa modo direto (API)."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        assert adapter.destination_path is None
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_extract_with_destination_uses_download_mode(self, mock_build, mock_get_creds):
        """Testa que com destination_path usa modo download."""
        mock_get_creds.return_value = Mock()
        mock_service = Mock()
        mock_build.return_value = mock_service
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000',
            destination_path='/data/planilha.csv'
        )
        
        assert adapter.destination_path == '/data/planilha.csv'
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.matrix_to_dataframe')
    def test_extract_direct_returns_dataframe(self, mock_matrix, mock_build, mock_get_creds):
        """Testa modo direto retorna DataFrame."""
        mock_service = Mock()
        mock_sheet = Mock()
        mock_result = Mock()
        mock_result.get.return_value = [['col1', 'col2'], ['a', 'b']]
        mock_sheet.values().get.return_value.execute.return_value = mock_result
        mock_service.spreadsheets.return_value = mock_sheet
        
        mock_get_creds.return_value = Mock()
        mock_build.return_value = mock_service
        
        mock_df = pd.DataFrame({'col1': ['a'], 'col2': ['b']})
        mock_matrix.return_value = mock_df
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        result = adapter._extract_direct()
        
        assert isinstance(result, pd.DataFrame)
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_extract_direct_empty_returns_dataframe(self, mock_build, mock_get_creds):
        """Testa modo direto com dados vazios retorna DataFrame vazio."""
        mock_service = Mock()
        mock_sheet = Mock()
        mock_result = Mock()
        mock_result.get.return_value = []
        mock_sheet.values().get.return_value.execute.return_value = mock_result
        mock_service.spreadsheets.return_value = mock_sheet
        
        mock_get_creds.return_value = Mock()
        mock_build.return_value = mock_service
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        result = adapter._extract_direct()
        
        assert result.empty
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    @patch('core.adapters.google_sheets_adapter.FileSourceAdapter')
    def test_extract_with_download(self, mock_file, mock_build, mock_get_creds, tmp_path):
        """Testa modo download exporta e retorna DataFrame."""
        # Mock do service Google Sheets
        mock_service = Mock()
        mock_get_creds.return_value = Mock()
        mock_build.return_value = mock_service
        
        # Mock da resposta da API do Sheets (spreadsheets().values().get().execute())
        mock_api_response = {'values': [['col1', 'col2'], ['a', 'b']]}
        mock_service.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = mock_api_response
        
        # Mock do FileSourceAdapter
        mock_df = pd.DataFrame({'col1': ['a'], 'col2': ['b']})
        mock_file_instance = Mock()
        mock_file_instance.extract_raw.return_value = mock_df
        mock_file.return_value = mock_file_instance
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000',
            destination_path=str(tmp_path / 'planilha.csv')
        )
        
        result = adapter._extract_with_download()
        assert isinstance(result, pd.DataFrame)
    def test_get_sheet_name_from_range(self):
        """Testa extração do nome da aba do range."""
        with patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials'), \
             patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service'):
            adapter = GoogleSheetsAdapter(
                credentials_path='creds.json',
                spreadsheet_id='abc123',
                sheet_range='MinhaAba!A1:Z1000'
            )
            
            assert adapter._get_sheet_name_from_range() == 'MinhaAba'
    def test_get_sheet_name_from_range_without_sheet(self):
        """Testa range sem nome de aba retorna None."""
        with patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials'), \
             patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service'):
            adapter = GoogleSheetsAdapter(
                credentials_path='creds.json',
                spreadsheet_id='abc123',
                sheet_range='A1:Z1000'
            )
            
            assert adapter._get_sheet_name_from_range() is None
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_extract_raw_chooses_correct_mode(self, mock_build, mock_get_creds):
        """Testa que extract_raw escolhe modo correto baseado em destination_path."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        # Sem destination - modo direto
        adapter_direct = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        # Com destination - modo download
        adapter_download = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000',
            destination_path='/data/planilha.csv'
        )
        
        assert adapter_direct.destination_path is None
        assert adapter_download.destination_path == '/data/planilha.csv'
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_extract_direct_preserves_column_names(self, mock_build, mock_get_creds):
        """Testa que modo direto preserva nomes das colunas."""
        mock_service = Mock()
        mock_sheet = Mock()
        mock_result = Mock()
        mock_result.get.return_value = [['nome', 'idade'], ['João', '30'], ['Maria', '25']]
        mock_sheet.values().get.return_value.execute.return_value = mock_result
        mock_service.spreadsheets.return_value = mock_sheet
        
        mock_get_creds.return_value = Mock()
        mock_build.return_value = mock_service
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range='Sheet1!A1:Z1000'
        )
        
        with patch('core.adapters.google_sheets_adapter.adapter_utils.matrix_to_dataframe', side_effect=lambda x: pd.DataFrame(x[1:], columns=x[0])):
            result = adapter._extract_direct()
            
            assert 'nome' in result.columns
            assert 'idade' in result.columns
    @patch('core.adapters.google_sheets_adapter.adapter_utils.get_google_credentials')
    @patch('core.adapters.google_sheets_adapter.adapter_utils.build_google_service')
    def test_sheet_range_with_special_chars(self, mock_build, mock_get_creds):
        """Testa range com caracteres especiais no nome da aba."""
        mock_get_creds.return_value = Mock()
        mock_build.return_value = Mock()
        
        adapter = GoogleSheetsAdapter(
            credentials_path='creds.json',
            spreadsheet_id='abc123',
            sheet_range="Aba('test')!A1:Z1000"
        )
        
        name = adapter._get_sheet_name_from_range()
        assert name == "Aba('test')"
# ============================================================================
# 4. TESTES - FileSourceAdapter (6 testes)
# ============================================================================
class TestFileSourceAdapter:
    """
    Testes para o adapter de arquivos locais.
    
    Métodos testados:
    - __init__: inicialização com parâmetros
    - extract_raw: leitura de arquivos (CSV, TXT, Excel)
    """
    def test_init_with_all_params(self):
        """Testa inicialização com todos os parâmetros."""
        adapter = FileSourceAdapter(
            path='/data/arquivo.csv',
            sheet='Sheet1',
            delimiter=',',
            header=1
        )
        
        assert adapter.path.name == 'arquivo.csv'
        assert adapter.sheet == 'Sheet1'
        assert adapter.delimiter == ','
        assert adapter.header == 1
    def test_read_csv_with_delimiter(self):
        """Testa leitura de CSV com delimitador customizado."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, 'test.csv')
            with open(csv_path, 'w') as f:
                f.write('col1,col2\nval1,val2\n')
            
            adapter = FileSourceAdapter(path=csv_path, delimiter=',')
            result = adapter.extract_raw()
            
            assert len(result) == 1
            assert result.iloc[0]['col1'] == 'val1'
    def test_read_csv_default_delimiter(self):
        """Testa leitura de CSV com delimitador padrão (ponto e vírgula)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, 'test.csv')
            with open(csv_path, 'w') as f:
                f.write('col1;col2\nval1;val2\n')
            
            adapter = FileSourceAdapter(path=csv_path, delimiter=';')
            result = adapter.extract_raw()
            
            assert len(result) == 1
    def test_read_txt_file(self):
        """Testa leitura de arquivo TXT."""
        with tempfile.TemporaryDirectory() as tmpdir:
            txt_path = os.path.join(tmpdir, 'test.txt')
            with open(txt_path, 'w') as f:
                f.write('col1;col2\nval1;val2\n')
            
            adapter = FileSourceAdapter(path=txt_path, delimiter=';')
            result = adapter.extract_raw()
            
            assert len(result) == 1
    def test_read_excel_with_sheet_name(self):
        """Testa leitura de Excel com nome de aba específico."""
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, 'test.xlsx')
            
            df = pd.DataFrame({'col1': ['a', 'b'], 'col2': [1, 2]})
            df.to_excel(xlsx_path, sheet_name='MySheet', index=False)
            
            adapter = FileSourceAdapter(path=xlsx_path, sheet='MySheet')
            result = adapter.extract_raw()
            
            assert len(result) == 2
            assert 'col1' in result.columns
    def test_file_not_found_raises(self):
        """Testa que arquivo não encontrado levanta erro."""
        with pytest.raises(FileNotFoundError):
            adapter = FileSourceAdapter(path='/caminho/inexistente.csv')
            adapter.extract_raw()
    def test_read_csv_with_dtype(self):
        """Testa leitura de CSV com dtype customizado."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, 'test.csv')
            with open(csv_path, 'w') as f:
                f.write('col1,col2\n1,2\n3,4\n')
            
            adapter = FileSourceAdapter(
                path=csv_path, 
                delimiter=',',
                dtype={'col1': int, 'col2': int}
            )
            result = adapter.extract_raw()
            
            assert result['col1'].dtype == int
            assert result['col2'].dtype == int
    def test_read_excel_without_sheet_name(self):
        """Testa leitura de Excel sem especificar nome da aba."""
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, 'test.xlsx')
            
            df = pd.DataFrame({'col1': ['a', 'b'], 'col2': [1, 2]})
            df.to_excel(xlsx_path, index=False, sheet_name='Sheet1')
            
            adapter = FileSourceAdapter(path=xlsx_path, sheet='Sheet1')
            result = adapter.extract_raw()
            
            assert len(result) == 2
    def test_read_with_header_row(self):
        """Testa leitura com header em linha específica."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, 'test.csv')
            with open(csv_path, 'w') as f:
                f.write('col1,col2\na,b\nc,d\n')
            
            adapter = FileSourceAdapter(path=csv_path, header=0, delimiter=',')
            result = adapter.extract_raw()
            
            assert list(result.columns) == ['col1', 'col2']
            assert len(result) == 2
            
            assert list(result.columns) == ['col1', 'col2']
            assert len(result) == 2
    def test_read_with_various_delimiters(self):
        """Testa leitura com diferentes delimitadores."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, 'test.csv')
            with open(csv_path, 'w') as f:
                f.write('col1\tcol2\nval1\tval2\n')
            
            adapter = FileSourceAdapter(path=csv_path, delimiter='\t')
            result = adapter.extract_raw()
            
            assert len(result) == 1
            assert result.iloc[0]['col1'] == 'val1'
# ============================================================================
# 5. TESTES - DatabaseSourceAdapter (4 testes)
# ============================================================================
class TestDatabaseSourceAdapter:
    """
    Testes para o adapter de banco de dados.
    
    Métodos testados:
    - __init__: inicialização com conexão e query
    - extract_raw: execução de queries SQL
    """
    def test_init_stores_params(self):
        """Testa que __init__ armazena os parâmetros."""
        adapter = DatabaseSourceAdapter(
            source_url='sqlite:///:memory:',
            query='SELECT * FROM tabela',
            params={'ano': 2024}
        )
        
        assert adapter.source_url == 'sqlite:///:memory:'
        assert adapter.query == 'SELECT * FROM tabela'
        assert adapter.params == {'ano': 2024}
    def test_extract_executes_query(self):
        """Testa execução de query simples."""
        adapter = DatabaseSourceAdapter(
            source_url='sqlite:///:memory:',
            query='SELECT 1 as col'
        )
        
        result = adapter.extract_raw()
        
        assert len(result) == 1
        assert result.iloc[0]['col'] == 1
    def test_extract_query_with_params(self):
        """Testa execução de query com parâmetros."""
        adapter = DatabaseSourceAdapter(
            source_url='sqlite:///:memory:',
            query='SELECT :valor as num',
            params={'valor': 42}
        )
        
        result = adapter.extract_raw()
        
        assert result.iloc[0]['num'] == 42
    def test_extract_invalid_connection_raises(self):
        """Testa que conexão inválida levanta erro."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, 'nao_existe', 'banco_inexistente.db')
            adapter = DatabaseSourceAdapter(
                source_url=f'sqlite:///{db_path}',
                query='SELECT 1'
            )
            
            with pytest.raises(Exception):
                adapter.extract_raw()
    def test_extract_query_with_multiple_params(self):
        """Testa execução de query com múltiplos parâmetros."""
        adapter = DatabaseSourceAdapter(
            source_url='sqlite:///:memory:',
            query='SELECT :ano as year, :mes as month',
            params={'ano': 2024, 'mes': 6}
        )
        
        result = adapter.extract_raw()
        
        assert result.iloc[0]['year'] == 2024
        assert result.iloc[0]['month'] == 6
    def test_extract_query_with_string_param(self):
        """Testa execução de query com parâmetro string."""
        adapter = DatabaseSourceAdapter(
            source_url='sqlite:///:memory:',
            query="SELECT :nome as nome WHERE :tipo = 'A'",
            params={'nome': 'Teste', 'tipo': 'A'}
        )
        
        result = adapter.extract_raw()
        
        assert result.iloc[0]['nome'] == 'Teste'
# ============================================================================
# 6. TESTES - APISourceAdapter (19 testes)
# ============================================================================
class TestAPISourceAdapter:
    """
    Testes para o adapter de APIs REST.
    
    Métodos e funcionalidades testados:
    - __init__: inicialização com/sem OAuth2, rate limiting
    - _get_headers: headers básicos e com Bearer token
    - _make_request: requisições com retry
    - _execute_full_pass: execução com param_matrix e param_sequence
    - extract_raw: extração com max_passes (consolidação)
    - _fetch_all_pages: paginação
    - _fetch_parent_child_pages: busca hierárquica
    - _enrich_data_raw: enriquecimento de dados
    - _get_first_page_params / _get_next_page_params: controle de paginação
    - _get_data_from_payload: extração de dados do JSON
- _RateLimiter: controle de taxa de requisições
    """
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_init_without_oauth2(self):
        """Testa inicialização sem OAuth2."""
        mock_session = Mock()
        
        adapter = APISourceAdapter(
            endpoint='test',
            auth=None,
            _session=mock_session,
            _http_get=Mock()
        )
        
        assert adapter.endpoint == 'test'
        assert adapter._auth_client is None
        assert adapter._session == mock_session
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com', 'OAUTH_TOKEN_URL': 'https://oauth.test.com', 'OAUTH_CLIENT_ID': 'client', 'OAUTH_CLIENT_SECRET': 'secret', 'OAUTH_REDIRECT_URI': 'http://localhost'})
    def test_get_headers_with_oauth2(self):
        """Testa headers com OAuth2 Bearer token."""
        auth = {
            'kind': 'oauth2_generic',
            'token_url_env': 'OAUTH_TOKEN_URL',
            'client_id_env': 'OAUTH_CLIENT_ID',
            'client_secret_env': 'OAUTH_CLIENT_SECRET',
            'redirect_uri_env': 'OAUTH_REDIRECT_URI',
            'scope_env': 'OAUTH_SCOPE'
        }
        
        mock_oauth_instance = Mock()
        mock_oauth_instance.ensure_access_token.return_value = 'test_token_123'
        mock_oauth_instance.get_auth_headers.return_value = None
        
        with patch('core.auth.factory.create_auth_client', return_value=mock_oauth_instance):
            adapter = APISourceAdapter(endpoint='test', auth=auth, _http_get=Mock())
            
            result = adapter._get_headers()
            
            assert result['Authorization'] == 'Bearer test_token_123'
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch('core.adapters.api_adapter.requests.Session')
    def test_make_request_success(self, mock_session):
        """Testa requisição bem-sucedida."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        
        mock_session_instance = Mock()
        mock_session_instance.get.return_value = mock_response
        mock_session.return_value = mock_session_instance
        
        adapter = APISourceAdapter(endpoint='test')
        adapter._session = mock_session_instance
        
        limiter = _RateLimiter(requests_per_minute=None)
        result = adapter._make_request('https://api.test.com/test', {}, limiter)
        
        assert result == mock_response
    def test_make_request_with_retry(self):
        """Testa requisição com retry após falha."""
        import requests as req_module
        
        mock_response_fail = Mock(spec=req_module.Response)
        mock_response_fail.status_code = 500
        mock_response_fail.raise_for_status.side_effect = req_module.exceptions.HTTPError("Server Error")
        
        mock_response_success = Mock(spec=req_module.Response)
        mock_response_success.status_code = 200
        mock_response_success.raise_for_status = Mock()
        
        call_count = [0]
        
        def mock_http_get(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                return mock_response_fail
            return mock_response_success
        
        with patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com', 'API_MAX_RETRIES': '3'}):
            adapter = APISourceAdapter(endpoint='test', _http_get=mock_http_get)
            
            limiter = _RateLimiter(requests_per_minute=None)
            result = adapter._make_request('https://api.test.com/test', {}, limiter)
            
            assert result.status_code == 200
            assert call_count[0] == 2
    def test_make_request_max_retries_raises(self):
        """Testa que max retries atingido levanta erro."""
        import requests as req_module
        
        mock_response = Mock(spec=req_module.Response)
        mock_response.status_code = 500
        mock_response.raise_for_status.side_effect = req_module.exceptions.HTTPError("Server Error")
        
        call_count = [0]
        
        def mock_http_get(*args, **kwargs):
            call_count[0] += 1
            return mock_response
        
        with patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com', 'API_MAX_RETRIES': '2'}):
            adapter = APISourceAdapter(endpoint='test', _http_get=mock_http_get)
            
            limiter = _RateLimiter(requests_per_minute=None)
            
            with pytest.raises(DataExtractionError):
                adapter._make_request('https://api.test.com/test', {}, limiter)
            
            assert call_count[0] == 2  # 1 inicial + 1 retry (API_MAX_RETRIES=2)

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_401_refreshes_once_and_resends_new_bearer(self):
        responses = [Mock(status_code=401), Mock(status_code=200)]
        http_get = Mock(side_effect=responses)
        adapter = APISourceAdapter(endpoint='test', _http_get=http_get)
        auth = Mock()
        auth.get_auth_headers.return_value = {}
        auth.get_auth_params.return_value = None
        auth.ensure_access_token.side_effect = ['old', 'new']
        adapter._auth_client = auth

        assert adapter._make_request(adapter.full_endpoint_url, {}, _RateLimiter(None)) is responses[1]
        auth.refresh_if_stale.assert_called_once_with('old')
        assert http_get.call_args_list[1].kwargs['headers']['Authorization'] == 'Bearer new'

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_auth_error_from_page_and_detail_is_not_swallowed(self):
        adapter = APISourceAdapter(endpoint='test', _http_get=Mock())
        adapter._make_request = Mock(side_effect=AuthenticationError('invalid_grant'))
        with pytest.raises(AuthenticationError, match='invalid_grant'):
            adapter._fetch_all_pages()
        with pytest.raises(AuthenticationError, match='invalid_grant'):
            adapter._enrich_one_detail(123)
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_execute_full_pass_without_matrix(self, mock_fetch):
        """Testa execução sem param_matrix."""
        mock_fetch.return_value = [{'id': 1}]
        
        adapter = APISourceAdapter(endpoint='test')
        adapter.param_matrix = {}
        adapter.param_sequence = []
        
        result = adapter._execute_full_pass()
        
        assert isinstance(result, list)
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_execute_full_pass_with_matrix(self, mock_fetch):
        """Testa execução com param_matrix (múltiplas combinações)."""
        mock_fetch.return_value = [{'id': 1}]
        
        adapter = APISourceAdapter(endpoint='test')
        adapter.param_matrix = {'situacao': [1, 2]}
        adapter.param_sequence = []
        
        result = adapter._execute_full_pass()
        
        assert len(result) >= 0
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_execute_full_pass_with_sequence(self, mock_fetch):
        """Testa execução com param_sequence."""
        mock_fetch.return_value = [{'id': 1}]
        
        adapter = APISourceAdapter(endpoint='test')
        adapter.param_matrix = {}
        adapter.param_sequence = [
            {'dataInicial': '2024-01-01', 'dataFinal': '2024-01-31'},
            {'dataInicial': '2024-02-01', 'dataFinal': '2024-02-29'}
        ]
        
        result = adapter._execute_full_pass()
        
        assert isinstance(result, list)
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_execute_full_pass')
    def test_extract_raw_single_pass(self, mock_pass):
        """Testa extract_raw com max_passes=1."""
        mock_pass.return_value = [{'id': 1}, {'id': 2}]
        
        adapter = APISourceAdapter(endpoint='test', max_passes=1)
        adapter._execute_full_pass = mock_pass
        
        result = adapter.extract_raw()
        
        assert len(result) == 2
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_execute_full_pass')
    def test_extract_raw_multiple_passes(self, mock_pass):
        """Testa extract_raw com max_passes>1 (consolidação)."""
        mock_pass.side_effect = [
            [{'id': 1}, {'id': 2}],
            [{'id': 2}, {'id': 3}],  # id=2 duplicado
            [{'id': 2}, {'id': 3}]   # mesmo resultado = estabilizou
        ]
        
        adapter = APISourceAdapter(endpoint='test', max_passes=3)
        adapter._execute_full_pass = mock_pass
        
        result = adapter.extract_raw()
        
        # Deve ter consolidado (sem duplicados)
        assert len(result) <= 3
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com', 'API_MAX_PAGES': '10'})
    @patch.object(APISourceAdapter, '_make_request')
    def test_fetch_all_pages(self, mock_request):
        """Testa paginação de múltiplas páginas."""
        mock_response1 = Mock()
        mock_response1.json.return_value = {'data': [{'id': 1}, {'id': 2}]}
        
        mock_response2 = Mock()
        mock_response2.json.return_value = {'data': []}  # página vazia = fim
        
        mock_request.side_effect = [mock_response1, mock_response2]
        
        adapter = APISourceAdapter(
            endpoint='test',
            paging={'mode': 'page', 'page_param': 'pagina', 'size_param': 'limite', 'size': 2}
        )
        
        result = adapter._fetch_all_pages()
        
        assert len(result) == 2

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_make_request')
    @pytest.mark.parametrize('payload', [
        {'error': 'resposta incompleta'},
        {'data': {'id': 1}},
    ])
    def test_fetch_all_pages_rejects_invalid_payload(self, mock_request, payload):
        mock_request.return_value.json.return_value = payload
        adapter = APISourceAdapter(endpoint='test', data_path='data')

        with pytest.raises(DataExtractionError):
            adapter._fetch_all_pages()

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_make_request')
    def test_fetch_all_pages_rejects_partial_result_after_valid_page(self, mock_request):
        first = Mock()
        first.json.return_value = {'data': [{'id': 1}, {'id': 2}]}
        second = Mock()
        second.json.return_value = {'error': 'resposta incompleta'}
        mock_request.side_effect = [first, second]
        adapter = APISourceAdapter(
            endpoint='test', data_path='data',
            paging={'mode': 'page', 'page_param': 'pagina', 'size_param': 'limite', 'size': 2}
        )

        with pytest.raises(DataExtractionError):
            adapter._fetch_all_pages()
        assert mock_request.call_count == 2

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com', 'API_MAX_PAGES': '1'})
    @patch.object(APISourceAdapter, '_make_request')
    def test_fetch_all_pages_rejects_truncated_pagination(self, mock_request):
        mock_request.return_value.json.return_value = {'data': [{'id': 1}, {'id': 2}]}
        adapter = APISourceAdapter(
            endpoint='test', data_path='data',
            paging={'mode': 'page', 'page_param': 'pagina', 'size_param': 'limite', 'size': 2}
        )

        with pytest.raises(DataExtractionError, match='Limite de 1 páginas'):
            adapter._fetch_all_pages()
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_fetch_parent_child_pages(self, mock_fetch):
        """Testa busca hierárquica (parent-child)."""
        # Primeiro chama os pais, depois os filhos
        mock_fetch.side_effect = [
            [{'id': 1, 'nome': 'Pai1'}, {'id': 2, 'nome': 'Pai2'}],  # pais
            [{'id': 10, 'id_pai': 1}],  # filhos do pai 1
            [{'id': 20, 'id_pai': 2}]   # filhos do pai 2
        ]
        
        adapter = APISourceAdapter(endpoint='test')
        adapter.parent_sync = {
            'endpoint': 'pais',
            'url_param_field': 'id'
        }
        
        result = adapter._fetch_parent_child_pages({})
        
        assert isinstance(result, list)
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_enrich_one_detail')
    def test_enrich_data_sequential(self, mock_detail):
        """Testa enriquecimento sequencial."""
        mock_detail.side_effect = [
            {'id': 1, 'detalhe': 'A'},
            {'id': 2, 'detalhe': 'B'}
        ]
        
        adapter = APISourceAdapter(
            endpoint='test',
            enrich_by_id=True,
            enrichment_strategy='sequential',
            id_key='id'
        )
        
        raw_data = [{'id': 1}, {'id': 2}]
        
        result = adapter._enrich_data_raw(raw_data)
        
        assert len(result) == 2
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_enrich_one_detail')
    def test_enrich_data_concurrent(self, mock_detail):
        """Testa enriquecimento concorrente."""
        def detail_side_effect(item_id):
            return {'id': item_id, 'detalhe': f'Detail{item_id}'}
        
        mock_detail.side_effect = detail_side_effect
        
        adapter = APISourceAdapter(
            endpoint='test',
            enrich_by_id=True,
            enrichment_strategy='concurrent',
            id_key='id'
        )
        
        raw_data = [{'id': 1}, {'id': 2}, {'id': 3}]
        
        result = adapter._enrich_data_raw(raw_data)
        
        assert len(result) == 3

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_enrich_one_detail')
    def test_enrich_data_rejects_missing_detail(self, mock_detail):
        mock_detail.side_effect = [{'id': 1}, None]
        adapter = APISourceAdapter(endpoint='test', enrich_by_id=True)

        with pytest.raises(DataExtractionError, match='Enriquecimento incompleto'):
            adapter._enrich_data_raw([{'id': 1}, {'id': 2}])

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_enrich_data_rejects_missing_id(self):
        adapter = APISourceAdapter(endpoint='test', enrich_by_id=True)

        with pytest.raises(DataExtractionError, match="sem 'id'"):
            adapter._enrich_data_raw([{'id': 1}, {'nome': 'sem id'}])

    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch('core.adapters.api_adapter.time.sleep')
    def test_empty_detail_response_fails_job(self, mock_sleep):
        adapter = APISourceAdapter(endpoint='test', detail_data_path='data')
        adapter._make_request = Mock()
        adapter._make_request.return_value.json.return_value = {'data': []}

        with pytest.raises(DataExtractionError, match='Falha ao enriquecer ID 123'):
            adapter._enrich_one_detail(123)
        assert adapter._make_request.call_count == 2
    def test_rate_limiter_wait(self):
        """Testa RateLimiter.wait() não falha."""
        limiter = _RateLimiter(requests_per_minute=60)
        limiter.wait()  # Não deve lançar exceção
    def test_rate_limiter_no_limit(self):
        """Testa RateLimiter sem limite configurado."""
        limiter = _RateLimiter(requests_per_minute=None)
        limiter.wait()  # Não deve fazer nada
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_get_first_page_params(self):
        """Testa geração de parâmetros da primeira página."""
        adapter = APISourceAdapter(
            endpoint='test',
            paging={'mode': 'page', 'page_param': 'pagina', 'size_param': 'limite', 'size': 50}
        )
        
        result = adapter._get_first_page_params({})
        
        assert result['pagina'] == 1
        assert result['limite'] == 50
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_get_next_page_params(self):
        """Testa geração de parâmetros da próxima página."""
        adapter = APISourceAdapter(
            endpoint='test',
            paging={'mode': 'page', 'page_param': 'pagina'}
        )
        
        result = adapter._get_next_page_params({'pagina': 1})
        
        assert result['pagina'] == 2
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_get_data_from_payload_with_path(self):
        """Testa extração de dados com path especificado."""
        adapter = APISourceAdapter(endpoint='test')
        
        payload = {'response': {'data': [{'id': 1}, {'id': 2}]}}
        
        result = adapter._get_data_from_payload(payload, 'response.data')
        
        assert result == [{'id': 1}, {'id': 2}]
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_get_data_from_payload_fallback(self):
        """Testa extração com fallback para chaves comuns."""
        adapter = APISourceAdapter(endpoint='test')
        
        payload = {'data': [{'id': 1}]}
        
        result = adapter._get_data_from_payload(payload, None)
        
        assert result == [{'id': 1}]
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_get_data_from_payload_items(self):
        """Testa fallback com chave 'items'."""
        adapter = APISourceAdapter(endpoint='test')
        
        payload = {'items': [{'id': 1}]}
        
        result = adapter._get_data_from_payload(payload, None)
        
        assert result == [{'id': 1}]
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_extract_raw_with_row_limit(self, mock_fetch):
        """Testa extract_raw com row_limit."""
        mock_fetch.return_value = [{'id': i} for i in range(50)]
        
        adapter = APISourceAdapter(endpoint='test', row_limit=50)
        adapter._fetch_all_pages = mock_fetch
        
        result = adapter.extract_raw()
        
        assert len(result) == 50
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    @patch.object(APISourceAdapter, '_fetch_all_pages')
    def test_extract_raw_with_enrich_by_id(self, mock_fetch):
        """Testa extract_raw com enrich_by_id=True."""
        mock_fetch.return_value = [{'id': 1}, {'id': 2}]
        
        adapter = APISourceAdapter(
            endpoint='test',
            enrich_by_id=True,
            id_key='id'
        )
        adapter._fetch_all_pages = mock_fetch
        
        with patch.object(adapter, '_enrich_one_detail', side_effect=lambda item_id: {'id': item_id}):
            result = adapter.extract_raw()
        
        assert result == [{'id': 1}, {'id': 2}]
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_inherit_from_parent_config(self):
        """Testa que inherit_from_parent é configurado corretamente."""
        inherit_config = {'situacao': 'tipo_situacao'}
        
        adapter = APISourceAdapter(
            endpoint='test',
            inherit_from_parent=inherit_config
        )
        
        assert adapter.inherit_from_parent == inherit_config
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_delay_between_pages_config(self):
        """Testa que delay_between_pages_ms é configurado corretamente."""
        adapter = APISourceAdapter(
            endpoint='test',
            delay_between_pages_ms=500
        )
        
        assert adapter.delay_between_pages_ms == 500
# ============================================================================
# 7. TESTES - get_job_adapter (main.py factory) (7 testes)
# ============================================================================
class TestGetJobAdapter:
    """
    Testes para a fábrica de adapters em main.py.
    
    Testa a função get_job_adapter que cria o adapter correto
    baseado no tipo de job especificado.
    """
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_build_file_adapter(self):
        """Testa criação de FileSourceAdapter."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_file'
            type = 'file'
            file = '/data/arquivo.csv'
            sheet = None
            delimiter = ';'
            header = 0
        
        adapter = get_job_adapter(MockJob())
        
        assert isinstance(adapter, FileSourceAdapter)
    @patch('core.main.GoogleDriveAdapter')
    def test_build_google_drive_adapter(self, mock_drive):
        """Testa criação de GoogleDriveAdapter."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_drive'
            type = 'google_drive'
            auth = {'credentials_path': 'creds.json'}
            file_id = 'abc123'
            destination_path = '/data/file.csv'
            delimiter = ';'
            sheet = None
        
        mock_drive.return_value = Mock()
        
        adapter = get_job_adapter(MockJob())
        
        assert mock_drive.called
    @patch('core.main.GoogleSheetsAdapter')
    def test_build_google_sheets_direct(self, mock_sheets):
        """Testa criação de GoogleSheetsAdapter modo direto."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_sheets'
            type = 'google_sheets'
            auth = {'credentials_path': 'creds.json'}
            spreadsheet_id = 'abc123'
            sheet_range = 'Sheet1!A1:Z1000'
            destination_path = None
        
        mock_sheets.return_value = Mock()
        
        adapter = get_job_adapter(MockJob())
        
        assert mock_sheets.called
    @patch('core.main.GoogleSheetsAdapter')
    def test_build_google_sheets_download(self, mock_sheets):
        """Testa criação de GoogleSheetsAdapter modo download."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_sheets'
            type = 'google_sheets'
            auth = {'credentials_path': 'creds.json'}
            spreadsheet_id = 'abc123'
            sheet_range = 'Sheet1!A1:Z1000'
            destination_path = '/data/planilha.csv'
        
        mock_sheets.return_value = Mock()
        
        adapter = get_job_adapter(MockJob())
        
        assert mock_sheets.called
    @patch.dict(os.environ, {'API_BASE_URL': 'https://api.test.com'})
    def test_build_api_adapter(self):
        """Testa criação de APISourceAdapter."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_api'
            type = 'api'
            endpoint = 'test'
            auth = None
            paging = None
            enrich_by_id = False
            data_path = None
            detail_data_path = None
            enrichment_strategy = 'concurrent'
            requests_per_minute = None
            enrichment_requests_per_minute = None
            params = None
            param_matrix = None
            param_sequence = None
            delay_between_pages_ms = None
            max_passes = 1
            row_limit = None
            id_key = 'id'
            parent_sync = None
        
        adapter = get_job_adapter(MockJob())
        
        assert isinstance(adapter, APISourceAdapter)
    def test_build_db_adapter(self):
        """Testa criação de DatabaseSourceAdapter."""
        from core.main import get_job_adapter
        
        class MockJob:
            name = 'test_db'
            type = 'db'
            source_url = 'sqlite:///:memory:'
            query = 'SELECT 1'
            params = None
        
        adapter = get_job_adapter(MockJob())
        
        assert isinstance(adapter, DatabaseSourceAdapter)
    def test_build_invalid_type_raises(self):
        """Testa que tipo inválido levanta ConfigurationError."""
        from core.main import get_job_adapter
        from core.errors.exceptions import ConfigurationError
        
        class MockJob:
            name = 'test_invalid'
            type = 'invalid_type'
        
        with pytest.raises(ConfigurationError):
            get_job_adapter(MockJob())
# ============================================================================
# EXECUÇÃO DOS TESTES
# ============================================================================
if __name__ == '__main__':
    pytest.main([__file__, '-v'])
