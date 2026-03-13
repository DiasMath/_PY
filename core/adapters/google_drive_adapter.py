import io
import os
import pandas as pd
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google.oauth2 import service_account

from core.adapters.base import SourceAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.errors.exceptions import DataExtractionError

class GoogleDriveAdapter(SourceAdapter):
    def __init__(self, credentials_path: str, file_id: str, destination_path: str, delimiter: str = ';', sheet=None):
        self.credentials_path = credentials_path
        self.file_id = file_id
        self.destination_path = destination_path
        self.delimiter = delimiter
        self.sheet = sheet
        self.scopes = ['https://www.googleapis.com/auth/drive.readonly']
        self.service = self._authenticate()

    def _authenticate(self):
        try:
            credentials = service_account.Credentials.from_service_account_file(
                self.credentials_path, scopes=self.scopes
            )
            return build('drive', 'v3', credentials=credentials, cache_discovery=False)
        except Exception as e:
            raise DataExtractionError(f"Erro na autenticação do Drive: {str(e)}")

    def extract_raw(self) -> pd.DataFrame:
        try:
            # Garante que a pasta existe com base no caminho passado no jobs.py
            os.makedirs(os.path.dirname(self.destination_path), exist_ok=True)
            
            # Baixa o arquivo
            request = self.service.files().get_media(fileId=self.file_id)
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            print(f"[{self.file_id}] Baixando arquivo do Drive para {self.destination_path}...")
            while done is False:
                done = downloader.next_chunk()
            
            with open(self.destination_path, 'wb') as f:
                f.write(fh.getvalue())
            
            # Usa o SEU FileSourceAdapter passando os parâmetros exatos
            return FileSourceAdapter(
                path=self.destination_path, 
                delimiter=self.delimiter, 
                sheet=self.sheet
            ).extract_raw()
            
        except Exception as e:
            raise DataExtractionError(f"Erro ao extrair do Drive: {str(e)}")