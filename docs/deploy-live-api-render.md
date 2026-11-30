# Publicar o Live API do DataMat

O Portal continua na Vercel. O serviço `core.live_api.app:app` roda como um
Web Service Python na Render e recebe somente as chamadas do proxy autenticado
do Portal. Os jobs ETL existentes não são iniciados por esse serviço.

## Antes de criar o serviço

- Revise `render.yaml`. O plano `1c-2g` e o disco persistente de 5 GB são
  recursos pagos; confirme o custo exibido pela Render antes de criar o serviço.
- O disco é necessário para manter conexões importadas, coletas retomáveis e
  tokens OAuth entre reinícios. O serviço deve ter uma instância e um worker,
  pois as execuções em andamento são mantidas em memória.
- Crie uma chave de produção aleatória de pelo menos 32 caracteres. Não a
  inclua no Git nem a envie por chat. Configure-a como
  `LIVE_API_INTERNAL_KEY` na Render e, depois, na Vercel.

## Render

1. Conecte o repositório `DiasMath/_PY` e a branch `main` à Render.
2. Crie um Blueprint a partir de `render.yaml` e revise o plano, o disco e o
   custo antes de confirmar. O serviço usa Python 3.13, instala
   `requirements-live.txt` e executa Uvicorn em `0.0.0.0:$PORT`.
3. Informe `LIVE_API_INTERNAL_KEY` no campo protegido solicitado pelo
   Blueprint. O arquivo já define os diretórios persistentes sob `/var/data`.
4. Aguarde o estado **Live**. Abra `https://<servico>.onrender.com/health` e
   confirme `{"status":"ok","live_sql_version":3}`.
5. Uma chamada a `/v1/sources` sem os cabeçalhos internos deve retornar 403.

O endereço `/health` é público para monitoramento. As rotas `/v1/*` exigem
`X-Live-API-Key` e `X-Live-User`. Não exponha a chave interna no navegador.

## Vercel

No projeto do Portal, configure as variáveis de ambiente **Production**:

- `LIVE_API_URL=https://<servico>.onrender.com` (sem barra final)
- `LIVE_API_INTERNAL_KEY` com o mesmo valor configurado na Render

Faça um novo deploy de `prod` depois de salvar as variáveis. Elas são usadas
somente pelas rotas servidoras do Next.js; não use o prefixo `NEXT_PUBLIC_`.

## Dados e credenciais locais

O catálogo local em `.live_api/` não é publicado pelo Git. Para a primeira
implantação, a opção mais simples é importar as conexões novamente pelo Portal
em produção. Informe as chaves das APIs no campo protegido da conexão.

Se for necessário **migrar o catálogo local**, copie-o com segurança para
`/var/data/catalog` no disco da Render. Os valores de API Key nele são
criptografados com `LIVE_API_INTERNAL_KEY`; use a mesma chave do ambiente de
origem ou edite cada conexão e informe a chave novamente. Não inclua o
catálogo, arquivos `.env` ou tokens em commits ou artefatos de CI.

Para conexões OAuth de tenant, o serviço lê:

- `/var/data/tenants/<TENANT>/config/.env`, contendo a URL base e as variáveis
  OAuth exigidas por `core/live_api/tenant_oauth.py`;
- `/var/data/secrets/oauth2_tokens_<CLIENT_ID>.json`, criado na autorização
  original ou por um novo fluxo de autorização.

Transfira esses arquivos por um canal seguro para o disco da Render. Não
transfira o diretório inteiro de `tenants/`: copie apenas os arquivos de
configuração necessários ao Live API e revise permissões de leitura. Uma
conexão Bling importada pode ser recriada no Portal, mas só executará consultas
depois que a configuração e os tokens OAuth estiverem disponíveis no serviço.

APIs que restringem por IP, como uma chave Brawl Stars criada para um IP local,
precisam permitir o IP de saída da Render antes do teste de produção.

## Validação

1. Em ambiente local, execute `python -m unittest core.tests.test_live_api -q`
   usando o ambiente virtual do Live API.
2. No Portal publicado, entre como administrador e abra o SQL Workbench.
3. Importe uma API pública sem autenticação, execute um `SELECT` e confira o
   resultado e as mensagens de coleta.
4. Teste uma conexão com chave, depois uma com OAuth. Confira que as conexões
   permanecem após reiniciar o serviço e que a coleta pode ser reutilizada.

O primeiro teste em produção deve usar uma API pública. Isso separa problemas
de comunicação Portal–Render dos problemas de credenciais da API externa.
