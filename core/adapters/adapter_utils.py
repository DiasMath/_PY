import io
import os
from typing import List, Optional

import pandas as pd
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from core.errors.exceptions import DataExtractionError


def get_google_credentials(credentials_path: str, scopes: List[str]):
    """
    Carrega credenciais service account a partir de um arquivo JSON.
    """
    if not os.path.exists(credentials_path):
        raise DataExtractionError(f"Credenciais não encontradas: {credentials_path}")
    
    try:
        return service_account.Credentials.from_service_account_file(
            credentials_path, scopes=scopes
        )
    except Exception as e:
        raise DataExtractionError(f"Erro ao carregar credenciais: {str(e)}")


def build_google_service(credentials, api_name: str, api_version: str):
    """
    Build genérico para qualquer Google API.
    """
    try:
        return build(api_name, api_version, credentials=credentials, cache_discovery=False)
    except Exception as e:
        raise DataExtractionError(f"Erro ao criar serviço {api_name} v{api_version}: {str(e)}")


def build_google_services(credentials):
    """
    Cria serviços Google Sheets + Drive com as mesmas credenciais.
    Retorna dict com 'sheets' (v4) e 'drive' (v3) services.
    """
    try:
        return {
            'sheets': build('sheets', 'v4', credentials=credentials, cache_discovery=False),
            'drive': build('drive', 'v3', credentials=credentials, cache_discovery=False)
        }
    except Exception as e:
        raise DataExtractionError(f"Erro ao criar serviços Google: {str(e)}")


def ensure_directory(file_path: str):
    """
    Cria o diretório do arquivo se não existir.
    """
    directory = os.path.dirname(file_path)
    if directory:
        os.makedirs(directory, exist_ok=True)


def save_bytes_to_file(data: bytes, destination_path: str):
    """
    Salva dados binários em arquivo.
    """
    ensure_directory(destination_path)
    with open(destination_path, 'wb') as f:
        f.write(data)


def download_binary_from_drive(service, file_id: str, destination_path: str) -> bytes:
    """
    Baixa arquivo binário do Google Drive.
    Retorna os bytes baixados.
    """
    try:
        request = service.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        
        while done is False:
            done = downloader.next_chunk()
        
        return fh.getvalue()
    except Exception as e:
        raise DataExtractionError(f"Erro ao baixar arquivo do Drive: {str(e)}")


def export_spreadsheet_to_file(service, spreadsheet_id: str, destination_path: str, 
                                  mime_type: str = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'):
    """
    Exporta uma planilha do Google Sheets para um arquivo local.
    
    Args:
        service: Serviço do Google Sheets
        spreadsheet_id: ID da planilha
        destination_path: Caminho local onde o arquivo será salvo
        mime_type: Tipo MIME do arquivo de saída
            - 'application/vnd.openxmlformats-officedocument.spreadsheetml.xlsx' (Excel)
            - 'text/csv' (CSV)
            - 'application/pdf' (PDF)
    """
    try:
        request = service.files().export(
            fileId=spreadsheet_id,
            mimeType=mime_type
        )
        
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        
        while done is False:
            done = downloader.next_chunk()
        
        data = fh.getvalue()
        save_bytes_to_file(data, destination_path)
        
        print(f"[{spreadsheet_id}] Planilha exportada para {destination_path}")
        return destination_path
        
    except Exception as e:
        raise DataExtractionError(f"Erro ao exportar planilha: {str(e)}")


def matrix_to_dataframe(values: List[List]) -> pd.DataFrame:
    """
    Transforma lista de listas (primeira linha = header) em DataFrame.
    """
    if not values:
        return pd.DataFrame()
    
    if len(values) == 1:
        print("Aviso: Apenas uma linha retornada (sem dados).")
        return pd.DataFrame(columns=values[0])
    
    return pd.DataFrame(values[1:], columns=values[0])