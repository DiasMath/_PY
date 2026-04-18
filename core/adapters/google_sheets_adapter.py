import pandas as pd

from core.adapters.base import SourceAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.adapters import adapter_utils
from core.errors.exceptions import DataExtractionError

SHEETS_SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']


class GoogleSheetsAdapter(SourceAdapter):
    """
    Adaptador para extração de dados do Google Sheets.
    Suporta dois modos:
    - Modo direto (default): acessa dados via API sem download físico
    - Modo download: exporta a planilha como arquivo local
    """

    def __init__(self, credentials_path: str, spreadsheet_id: str, sheet_range: str,
                 destination_path: str = None):
        self.credentials_path = credentials_path
        self.spreadsheet_id = spreadsheet_id
        self.sheet_range = sheet_range
        self.destination_path = destination_path
        self.service = self._authenticate()

    def _authenticate(self):
        credentials = adapter_utils.get_google_credentials(self.credentials_path, SHEETS_SCOPES)
        return adapter_utils.build_google_service(credentials, 'sheets', 'v4')

    def extract_raw(self) -> pd.DataFrame:
        """
        Método exigido pelo datamat.py.
        Se destination_path for fornecido, baixa o arquivo.
        Caso contrário, acessa diretamente via API.
        """
        try:
            if self.destination_path:
                return self._extract_with_download()
            else:
                return self._extract_direct()
        except Exception as e:
            raise DataExtractionError(f"Erro ao extrair dados do Google Sheets: {str(e)}")

    def _extract_direct(self) -> pd.DataFrame:
        """Extrai dados diretamente via API (sem download físico)."""
        print(f"Buscando dados no Sheets API (ID: {self.spreadsheet_id[:10]}... | Range: {self.sheet_range})")
        
        sheet = self.service.spreadsheets()
        result = sheet.values().get(
            spreadsheetId=self.spreadsheet_id,
            range=self.sheet_range
        ).execute()

        values = result.get('values', [])

        if not values:
            print("Aviso: Nenhum dado retornado do Google Sheets.")
            return pd.DataFrame()

        df = adapter_utils.matrix_to_dataframe(values)
        print(f"Sucesso: {len(df)} linhas extraídas.")
        return df

    def _extract_with_download(self) -> pd.DataFrame:
        """Exporta a planilha como arquivo e lê localmente."""
        print(f"Baixando planilha do Sheets para {self.destination_path}...")
        
        adapter_utils.export_spreadsheet_to_file(
            service=self.service,
            spreadsheet_id=self.spreadsheet_id,
            destination_path=self.destination_path,
            mime_type='text/csv'
        )
        
        delimiter = ';'  
        sheet = None
        if self.destination_path.endswith('.xlsx') or self.destination_path.endswith('.xls'):
            sheet = self._get_sheet_name_from_range()
        
        return FileSourceAdapter(
            path=self.destination_path,
            delimiter=delimiter,
            sheet=sheet
        ).extract_raw()

    def _get_sheet_name_from_range(self) -> str:
        """Extrai o nome da aba do range (ex: 'Sheet1!A1:Z100' -> 'Sheet1')."""
        if '!' in self.sheet_range:
            return self.sheet_range.split('!')[0]
        return None