import pandas as pd

from core.adapters.base import SourceAdapter
from core.adapters.file_adapter import FileSourceAdapter
from core.adapters import adapter_utils
from core.errors.exceptions import DataExtractionError

DRIVE_SCOPES = ['https://www.googleapis.com/auth/drive.readonly']


class GoogleDriveAdapter(SourceAdapter):
    def __init__(self, credentials_path: str, file_id: str, destination_path: str, 
                 delimiter: str = ';', sheet=None):
        self.credentials_path = credentials_path
        self.file_id = file_id
        self.destination_path = destination_path
        self.delimiter = delimiter
        self.sheet = sheet
        self.service = self._authenticate()

    def _authenticate(self):
        credentials = adapter_utils.get_google_credentials(self.credentials_path, DRIVE_SCOPES)
        return adapter_utils.build_google_service(credentials, 'drive', 'v3')

    def extract_raw(self) -> pd.DataFrame:
        try:
            data = adapter_utils.download_binary_from_drive(self.service, self.file_id, self.destination_path)
            adapter_utils.save_bytes_to_file(data, self.destination_path)
            
            print(f"[{self.file_id}] Baixando arquivo do Drive para {self.destination_path}...")
            
            return FileSourceAdapter(
                path=self.destination_path, 
                delimiter=self.delimiter, 
                sheet=self.sheet
            ).extract_raw()
            
        except Exception as e:
            raise DataExtractionError(f"Erro ao extrair do Drive: {str(e)}")