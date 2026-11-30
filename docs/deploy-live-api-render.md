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
  mantidas em memória. Para caber nos 512 MB, o Blueprint limita cada extração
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

1. Conecte o repositório `DiasMath/_PY` e a branch `main` à Render.
2. Crie um Blueprint a partir de `render.yaml` e confirme que o plano exibido é
   **Free**, sem disco ou recurso pago. O serviço usa Python 3.13, instala
   `requirements-live.txt` e executa Uvicorn em `0.0.0.0:$PORT`.
3. Informe `LIVE_API_INTERNAL_KEY` no campo protegido solicitado pelo
   Blueprint. O arquivo usa diretórios temporários sob `/tmp/datamat-live-api`.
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

O primeiro teste em produção deve usar uma API pública. Isso separa problemas
de comunicação Portal–Render dos problemas de credenciais da API externa.
