# Armazenamento Live API no Google Drive

O modo `drive` salva fontes importadas, páginas coletadas, configuração de tenants OAuth e tokens renovados em `appDataFolder`, uma área privada da aplicação no Google Drive. Os arquivos são criptografados antes do upload com uma chave derivada de `LIVE_API_INTERNAL_KEY`. O disco do Render é usado apenas para trabalho temporário. Mantenha a mesma chave interna ao reiniciar ou publicar; trocá-la sem migrar os arquivos impede a leitura dos dados salvos.

## Criar a autorização

1. No [Google Cloud Console](https://console.cloud.google.com/), crie ou escolha um projeto e ative a [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
2. Configure a [tela de consentimento OAuth](https://console.cloud.google.com/auth/overview), usando a conta Google que será dona do armazenamento. Adicione o escopo `https://www.googleapis.com/auth/drive.appdata`. Para armazenamento de uma só conta, escolha um projeto OAuth **Pessoal**: somente a conta que criou o projeto pode autorizar o app, e o refresh token não recebe a expiração de sete dias do modo External/Testing. Se precisar de outras contas, use External e conclua a publicação e verificação exigidas pelo Google. O modo do projeto não pode ser alterado depois da criação.
3. Crie um cliente OAuth do tipo **Desktop app** em [Clients](https://console.cloud.google.com/auth/clients) e baixe o JSON. Guarde esse JSON fora do repositório.
4. No computador que tem navegador, execute:

   ```powershell
   D:\DATAMAT\_PY\.venv-live\Scripts\python.exe scripts\google_drive_authorize.py --client-secrets "C:\caminho\client_secret.json" --output-env ".secrets\live-api-drive.dpapi.json"
   ```

   A autorização abre no navegador e volta ao terminal. O script salva as quatro variáveis criptografadas com DPAPI para a conta Windows atual; ele não imprime os segredos. Se o navegador padrão não acessar o Google, execute com `--no-browser` e abra a URL exibida em outro navegador. O callback local precisa alcançar o computador que está executando o script. O parâmetro `--client-secrets` também aceita um arquivo local `{"client_json_dpapi":"..."}` com o JSON do cliente protegido por DPAPI para a mesma conta Windows.

5. Na Render, configure `LIVE_API_STORAGE=drive`, `LIVE_API_DRIVE_CLIENT_ID`, `LIVE_API_DRIVE_CLIENT_SECRET` e `LIVE_API_DRIVE_REFRESH_TOKEN`. Preserve `LIVE_API_INTERNAL_KEY`. Se exportar temporariamente as variáveis descriptografadas para usar **Import from .env**, apague o arquivo `.env` local logo após importar. Nunca envie o JSON do cliente ou o arquivo de variáveis ao Git. Publique o backend depois de configurar todas as variáveis.
6. No Portal, abra uma fonte API, execute uma consulta paginada com **Executar no navegador** e **Reutilizar dados salvos**. Reabra o serviço Render ou espere o reinício; a mesma consulta deve usar as páginas recuperadas do Drive, sem repetir os GETs externos.

## Migrar entre projetos OAuth

Um novo cliente OAuth tem seu próprio `appDataFolder`; os arquivos não aparecem automaticamente no projeto novo. Autorize a **mesma conta Google** nos dois projetos e faça uma cópia verificada dos arquivos ainda criptografados:

```powershell
python scripts\migrate_drive_appdata.py --source-env ".secrets\drive-antigo.dpapi.json" --target-env ".secrets\drive-novo.dpapi.json"
python scripts\migrate_drive_appdata.py --source-env ".secrets\drive-antigo.dpapi.json" --target-env ".secrets\drive-novo.dpapi.json" --apply
```

O primeiro comando apenas conta os arquivos pendentes. O segundo copia cada `datamat-live-*`, compara o SHA-256 do conteúdo no destino e não apaga a origem. Se já existir um arquivo de mesmo nome com conteúdo diferente, interrompe a migração. Os dois arquivos DPAPI devem ser legíveis pela conta Windows que executa o script. **Preserve `LIVE_API_INTERNAL_KEY`** na Render, pois ela é necessária para descriptografar os dados depois da cópia. Depois da migração, substitua apenas `LIVE_API_DRIVE_CLIENT_ID`, `LIVE_API_DRIVE_CLIENT_SECRET` e `LIVE_API_DRIVE_REFRESH_TOKEN` na Render e valide uma consulta real no Portal.

O projeto OAuth externo anterior pode permanecer como cópia de segurança até a validação. Se o projeto novo for Pessoal, somente a conta Google que o criou poderá autorizar o cliente.

## Migrar fontes locais Bling e Brawl para produção

O script `scripts/migrate_local_live_sources.py` faz uma prévia sem escrever no Drive. Selecione as fontes com `--include bling` ou `--include brawl`; sem essa opção, seleciona ambas. Para o Bling, copia somente os campos `API_BASE_URL` e `OAUTH_*` necessários ao runtime e os campos necessários do cache de tokens. Ele não copia o `.env` inteiro do tenant nem senhas de bancos de dados. Para o Brawl, descriptografa a API key com a chave local e cifra novamente com a chave interna de produção. A conta local e a conta do Portal devem ter o mesmo hash de usuário. O script preserva os IDs das fontes e recusa sobrescrever artefatos diferentes.

```powershell
python scripts\migrate_local_live_sources.py `
  --source-folder "D:\DATAMAT\_PY\.live_api\<hash-da-conta>" `
  --local-env "D:\DATAMAT\_PY\.env.live" `
  --drive-env ".secrets\live-api-drive-personal.dpapi.json" `
  --tenant-config "D:\DATAMAT\_PY\tenants\LOJAJUNTOS\config\.env" `
  --tenant-tokens-dir "D:\DATAMAT\_PY\.secrets" `
  --include bling
```

Após revisar a prévia e obter autorização para enviar os segredos ao Drive, use o mesmo comando com `--production-key-env ".secrets\render-internal-key.dpapi.json" --apply`. Esse arquivo DPAPI deve conter apenas `LIVE_API_INTERNAL_KEY` cifrada para a conta Windows atual e permanecer fora do Git. O script valida cada gravação lendo o artefato de volta.

Antes de migrar o Bling, renove o token local para copiar o refresh token mais recente e interrompa outras execuções locais que usem a mesma conta OAuth. Se o provedor rotacionar o refresh token em produção, o cache local deixará de ser válido; o cache no Drive passa a ser o principal.

A chave atual do Brawl Stars permite apenas um IP que não está nos blocos de saída informados pelo serviço Render. Migrar essa chave sem substituí-la não tornará as consultas do Brawl funcionais. Crie uma chave apropriada para o endereço de saída usado em produção ou use um serviço de saída fixa antes de habilitar a fonte. Os IPs padrão da Render são compartilhados e podem variar dentro dos blocos da região.

O Portal não precisa receber os valores de OAuth do Drive. Ele já usa `LIVE_API_INTERNAL_KEY` para falar com o backend. A conta Google que autoriza o script é a única dona do `appDataFolder`; essa área não aparece como pasta comum no Meu Drive.

Para voltar temporariamente ao armazenamento local, ajuste `LIVE_API_STORAGE=local`. Dados já gravados no Drive continuam lá, mas a instância local não os lerá até voltar a `drive`.
