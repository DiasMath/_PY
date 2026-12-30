# Publicar o Live API do DataMat

O Portal continua na Vercel. O serviço `core.live_api.app:app` roda como um
Web Service Python na Render e recebe somente as chamadas do proxy autenticado
do Portal. Os jobs ETL existentes não são iniciados por esse serviço.

## Limites do plano gratuito

- `render.yaml` usa o plano `free` (512 MB) sem disco persistente. A Render
  suspende o serviço após 15 minutos sem tráfego; a primeira chamada seguinte
  pode levar cerca de um minuto.
- O sistema de arquivos é temporário. Com `LIVE_API_STORAGE=drive`, fontes,
  coletas e tokens OAuth são cifrados e persistidos no `appDataFolder` do Google
  Drive. Veja [live-api-google-drive.md](live-api-google-drive.md). Execuções
  ainda em andamento não sobrevivem ao reinício do serviço.
- O serviço usa uma instância e um worker, pois as execuções em andamento são
  mantidas em memória. Para caber nos 512 MB, a configuração limita cada extração
  simples a 5.000 registros e cada resposta SQL a 1.000 linhas.
- O plano Free não oferece shell. O fluxo OAuth de tenant precisa de
  provisionamento seguro da configuração e dos tokens no Drive; para as fontes
  locais Bling e Brawl, o procedimento está em
  [live-api-google-drive.md](live-api-google-drive.md).
- Os limites gratuitos de horas, banda e builds podem suspender o serviço ou
  gerar cobrança caso a conta tenha forma de pagamento. Confira os limites da
  sua conta Render.
- Crie uma chave de produção aleatória de pelo menos 32 caracteres. Não a
  inclua no Git nem a envie por chat. Configure-a como
  `LIVE_API_INTERNAL_KEY` na Render e, depois, na Vercel.

## Render

Na verificação de 30/12/2026, o serviço da conta
`matheusdiassandes@outlook.com` estava suspenso por esgotar a cota gratuita.
O backend foi recriado na conta
`sandesdiasmatheus@gmail.com`; o serviço antigo continua suspenso e não deve
ser usado como destino do Portal. A chave interna e as credenciais OAuth do
Drive foram mantidas para preservar o acesso aos dados cifrados existentes.

O serviço `datamat-live-api-sandes` foi criado manualmente a partir da URL
pública de `DiasMath/_PY`, branch `main`, no plano **Free**. Não foi instalado um Blueprint:
`render.yaml` permanece como referência versionada para a configuração. Isso
evita que uma mudança futura no arquivo altere automaticamente o plano do
serviço. A integração GitHub não foi ampliada para o repositório `_PY`.

- Runtime: Python 3, versão 3.13 definida por `.python-version`.
- Build: `pip install -r requirements-live.txt`.
- Start: `uvicorn core.live_api.app:app --host 0.0.0.0 --port $PORT --workers 1`.
- Health Check Path: `/health`.
- Variáveis: `LIVE_API_INTERNAL_KEY` (segredo), `LIVE_API_CATALOG_DIR` =
  `/tmp/datamat-live-api/catalog`, `LIVE_API_TENANTS_DIR` =
  `/tmp/datamat-live-api/tenants`, `LIVE_API_SECRETS_DIR` =
  `/tmp/datamat-live-api/secrets`, `LIVE_API_EXECUTION_WORKERS` = `1`,
  `LIVE_API_MAX_RECORDS` = `5000`, `LIVE_API_MAX_RESULTS` = `1000` e
  `LIVE_API_STORAGE` = `drive`, com as três credenciais OAuth do Drive. Os
  limites de coleta e resultado são configuráveis na Render.
- Auto-Deploy: Off. Para publicar um novo commit de `main`, abra o serviço na
  Render e use **Manual Deploy** após revisar o commit.

O serviço está em `https://datamat-live-api-sandes.onrender.com`. `/health`
respondeu `{"status":"ok","live_sql_version":3}`. Uma chamada autenticada a
`/v1/sources` respondeu HTTP 200 e consultou o armazenamento no Drive para um
usuário de teste sem fontes. Confira novamente após cada deploy manual.

O endereço `/health` é público para monitoramento. As rotas `/v1/*` exigem
`X-Live-API-Key` e `X-Live-User`. Não exponha a chave interna no navegador.

No cronjob.org, use `HEAD https://datamat-live-api-sandes.onrender.com/health`
para acordar o serviço no plano Free. A página temporária de inicialização da Render
pode exceder o limite de resposta do cronjob.org com `GET`. O endpoint aceita
`HEAD` com HTTP 200 e corpo vazio; o `GET` continua disponível para o health
check da Render. Após publicar a mudança, execute um teste no cronjob.org e
confirme o status antes de habilitar o agendamento.
O job existente (ID `8979192`) teve a URL alterada e permanece desativado.

## Vercel

No projeto do Portal, configure as variáveis de ambiente **Production**:

- `LIVE_API_URL=https://datamat-live-api-sandes.onrender.com` (sem barra final)
- `LIVE_API_INTERNAL_KEY` com o mesmo valor configurado na Render

As duas variáveis estão salvas como **Secret** em **Production**. A URL nova foi
aplicada por um novo deploy de produção em 30/12/2026. Elas são usadas somente
pelas rotas servidoras do Next.js; não use o prefixo `NEXT_PUBLIC_`.

## Dados e credenciais locais

O catálogo local em `.live_api/` não é publicado pelo Git. Conexões criadas no
Portal são persistidas no Drive cifradas e reaparecem após reinícios da Render.
Não inclua catálogo, arquivos `.env` ou tokens em commits ou artefatos de CI.

Conexões OAuth de tenant, como Bling, exigem configuração e tokens no Drive. A
migração local do Bling está preparada, mas ainda depende de autorização para
copiar seu client secret e refresh token. O teste OAuth em produção continua
pendente.

APIs que restringem por IP, como uma chave Brawl Stars criada para um IP local,
precisam permitir o IP de saída da Render antes do teste de produção.

## Validação

1. Em ambiente local, execute `python -m unittest core.tests.test_live_api -q`
   usando o ambiente virtual do Live API.
2. No Portal publicado, entre como administrador e abra o SQL Workbench.
3. Importe uma API pública sem autenticação, execute um `SELECT` e confira o
   resultado e as mensagens de coleta.
4. Após uma suspensão ou reinício, confirme que as conexões e coletas salvas
   reaparecem. Teste separadamente as credenciais de cada nova API.

O primeiro teste em produção usou a OpenAPI da Petstore. A consulta
`SELECT * FROM pet_find_by_status WHERE status = 'available'` retornou 76 linhas
de uma página; as mensagens registraram a chamada à API e o processamento no
DuckDB. Isso valida a ponte Portal–Render com uma API pública. O teste de uma
API com chave em produção ainda não foi concluído. A persistência no Drive foi
validada com uma fonte pública e uma consulta SQL após o deploy.
