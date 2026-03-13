import os
import pandas as pd
from google.oauth2 import service_account
from googleapiclient.discovery import build

from core.adapters.base import SourceAdapter
from core.errors.exceptions import DataExtractionError

class GoogleSheetsAdapter(SourceAdapter):
    """
    Adaptador para extração direta de dados do Google Sheets (sem download físico).
    """

    def __init__(self, credentials_path: str, spreadsheet_id: str, sheet_range: str):
        self.credentials_path = credentials_path
        self.spreadsheet_id = spreadsheet_id
        self.sheet_range = sheet_range
        self.scopes = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        self.service = self._authenticate()

    def _authenticate(self):
        try:
            if not os.path.exists(self.credentials_path):
                raise FileNotFoundError(f"Credenciais não encontradas: {self.credentials_path}")
            
            credentials = service_account.Credentials.from_service_account_file(
                self.credentials_path, scopes=self.scopes
            )
            return build('sheets', 'v4', credentials=credentials, cache_discovery=False)
        except Exception as e:
            raise DataExtractionError(f"Falha na autenticação do Sheets: {str(e)}")

    def extract_raw(self) -> pd.DataFrame:
        """Método exigido pelo datamat.py."""
        try:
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

            # Transforma a matriz em DataFrame usando a primeira linha como cabeçalho
            df = pd.DataFrame(values[1:], columns=values[0])
            print(f"Sucesso: {len(df)} linhas extraídas.")
            return df

        except Exception as e:
            raise DataExtractionError(f"Erro ao extrair dados do Google Sheets: {str(e)}")