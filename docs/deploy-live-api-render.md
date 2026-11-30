# Publicar o Live API do DataMat

O Portal continua na Vercel. O serviço `core.live_api.app:app` roda como um
Web Service Python na Render e recebe somente as chamadas do proxy autenticado
do Portal. Os jobs ETL existentes não são iniciados por esse serviço.

## Limites do plano gratuito

- `render.yaml` usa o plano `free` (512 MB) sem disco persistente. A Render
  suspende o serviço após 15 minutos sem tráfego; a primeira chamada seguinte
  pode levar cerca de um minuto.
- O sistema de arquivos é temporário. **Conexões importadas, coletas salvas e
  tokens OAuth desaparecem** quando o serviço suspende, reinicia ou recebe um
  novo deploy. O plano gratuito serve para validar a ponte e fazer testes,
  não para guardar configurações de uso contínuo.
- O serviço usa uma instância e um worker, pois as execuções em andamento são
  mantidas em memória. Para caber nos 512 MB, a configuração limita cada extração
  simples a 5.000 registros e cada resposta SQL a 1.000 linhas.
- O plano Free não oferece shell nem transferência de arquivos para o serviço.
  O fluxo OAuth de tenant, que depende de arquivos de configuração e token,
  precisa de armazenamento durável e de um modo seguro de provisioná-los antes
  de ser usado em produção.
- Os limites gratuitos de horas, banda e builds podem suspender o serviço ou
  gerar cobrança caso a conta tenha forma de pagamento. Confira os limites da
  sua conta Render.
- Crie uma chave de produção aleatória de pelo menos 32 caracteres. Não a
  inclua no Git nem a envie por chat. Configure-a como
  `LIVE_API_INTERNAL_KEY` na Render e, depois, na Vercel.

## Render

O serviço `datamat-live-api` foi criado manualmente a partir da URL pública de
`DiasMath/_PY`, branch `main`, no plano **Free**. Não foi instalado um Blueprint:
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
  `LIVE_API_MAX_RECORDS` = `5000` e `LIVE_API_MAX_RESULTS` = `1000`.
- Auto-Deploy: Off. Para publicar um novo commit de `main`, abra o serviço na
  Render e use **Manual Deploy** após revisar o commit.

O serviço está em `https://datamat-live-api.onrender.com`. `/health` respondeu
`{"status":"ok","live_sql_version":3}` e `/v1/sources` sem os cabeçalhos
internos recusou acesso. Confira novamente após cada deploy manual.

O endereço `/health` é público para monitoramento. As rotas `/v1/*` exigem
`X-Live-API-Key` e `X-Live-User`. Não exponha a chave interna no navegador.

## Vercel

No projeto do Portal, configure as variáveis de ambiente **Production**:

- `LIVE_API_URL=https://datamat-live-api.onrender.com` (sem barra final)
- `LIVE_API_INTERNAL_KEY` com o mesmo valor configurado na Render

As duas variáveis foram salvas como **Secret** em **Production** e aplicadas por
um novo deploy de `prod`. Elas são usadas somente pelas rotas servidoras do
Next.js; não use o prefixo `NEXT_PUBLIC_`.

## Dados e credenciais locais

O catálogo local em `.live_api/` não é publicado pelo Git. Importe uma API
pública pelo Portal em produção para o primeiro teste. Também é possível testar
uma API com chave no campo protegido da conexão, sabendo que a conexão será
perdida quando o serviço suspender. Não inclua catálogo, arquivos `.env` ou
tokens em commits ou artefatos de CI.

Conexões OAuth de tenant, como Bling, exigem configuração e tokens em arquivos.
O plano Free não oferece armazenamento durável nem shell para provisioná-los.
Não considere o teste OAuth de produção concluído neste plano.

APIs que restringem por IP, como uma chave Brawl Stars criada para um IP local,
precisam permitir o IP de saída da Render antes do teste de produção.

## Validação

1. Em ambiente local, execute `python -m unittest core.tests.test_live_api -q`
   usando o ambiente virtual do Live API.
2. No Portal publicado, entre como administrador e abra o SQL Workbench.
3. Importe uma API pública sem autenticação, execute um `SELECT` e confira o
   resultado e as mensagens de coleta.
4. Teste uma conexão com chave. Após uma suspensão, confirme que o catálogo
   temporário foi apagado e importe a conexão novamente.

O primeiro teste em produção usou a OpenAPI da Petstore. A consulta
`SELECT * FROM pet_find_by_status WHERE status = 'available'` retornou 76 linhas
de uma página; as mensagens registraram a chamada à API e o processamento no
DuckDB. Isso valida a ponte Portal–Render com uma API pública. O teste de uma
API com chave e a persistência após suspensão ainda não foram concluídos.
