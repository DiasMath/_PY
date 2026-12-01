# Armazenamento Live API no Google Drive

O modo `drive` salva fontes importadas, páginas coletadas, configuração de tenants OAuth e tokens renovados em `appDataFolder`, uma área privada da aplicação no Google Drive. Os arquivos são criptografados antes do upload com uma chave derivada de `LIVE_API_INTERNAL_KEY`. O disco do Render é usado apenas para trabalho temporário. Mantenha a mesma chave interna ao reiniciar ou publicar; trocá-la sem migrar os arquivos impede a leitura dos dados salvos.

## Criar a autorização

1. No [Google Cloud Console](https://console.cloud.google.com/), crie ou escolha um projeto e ative a [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
2. Configure a [tela de consentimento OAuth](https://console.cloud.google.com/auth/overview), usando a conta Google que será dona do armazenamento. Adicione o escopo `https://www.googleapis.com/auth/drive.appdata`. Se usar o modo **Testing**, adicione essa conta como usuário de teste. Para manter um refresh token por mais de sete dias, publique o app OAuth em produção conforme as regras do Google.
3. Crie um cliente OAuth do tipo **Desktop app** em [Clients](https://console.cloud.google.com/auth/clients) e baixe o JSON. Guarde esse JSON fora do repositório.
4. No computador que tem navegador, execute:

   ```powershell
   D:\DATAMAT\_PY\.venv-live\Scripts\python.exe scripts\google_drive_authorize.py --client-secrets "C:\caminho\client_secret.json" --output-env ".secrets\live-api-drive.dpapi.json"
   ```

   A autorização abre no navegador e volta ao terminal. O script salva as quatro variáveis criptografadas com DPAPI para a conta Windows atual; ele não imprime os segredos. Se o navegador padrão não acessar o Google, execute com `--no-browser` e abra a URL exibida em outro navegador. O callback local precisa alcançar o computador que está executando o script.

5. Na Render, configure `LIVE_API_STORAGE=drive`, `LIVE_API_DRIVE_CLIENT_ID`, `LIVE_API_DRIVE_CLIENT_SECRET` e `LIVE_API_DRIVE_REFRESH_TOKEN`. Preserve `LIVE_API_INTERNAL_KEY`. Se exportar temporariamente as variáveis descriptografadas para usar **Import from .env**, apague o arquivo `.env` local logo após importar. Nunca envie o JSON do cliente ou o arquivo de variáveis ao Git. Publique o backend depois de configurar todas as variáveis.
6. No Portal, abra uma fonte API, execute uma consulta paginada com **Executar no navegador** e **Reutilizar dados salvos**. Reabra o serviço Render ou espere o reinício; a mesma consulta deve usar as páginas recuperadas do Drive, sem repetir os GETs externos.

No projeto Google Cloud **Datamat**, a Drive API foi ativada e o cliente OAuth de desktop foi criado com o escopo `drive.appdata`. A conta administradora foi adicionada como usuária de teste. **O app ainda está em modo Testing**: nesse modo, o refresh token pode expirar em sete dias. Para uso contínuo, conclua o branding OAuth com os links públicos reais do DataMat e publique o app em produção. Não invente uma Política de Privacidade ou Termos de Serviço apenas para liberar esse passo.

O Portal não precisa receber os valores de OAuth do Drive. Ele já usa `LIVE_API_INTERNAL_KEY` para falar com o backend. A conta Google que autoriza o script é a única dona do `appDataFolder`; essa área não aparece como pasta comum no Meu Drive.

Para voltar temporariamente ao armazenamento local, ajuste `LIVE_API_STORAGE=local`. Dados já gravados no Drive continuam lá, mas a instância local não os lerá até voltar a `drive`.
