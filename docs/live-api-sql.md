# Live API SQL Workbench

Para publicar o serviço Python na Render e conectá-lo ao Portal na Vercel,
veja [o guia de produção](deploy-live-api-render.md).

O Portal (localhost:3000) autentica o usuário com Firebase e encaminha as chamadas
`/api/sql/live/*` ao FastAPI local (`127.0.0.1:8002`). O proxy acrescenta
`X-Live-API-Key` e `X-Live-User`; nenhum segredo da fonte vai ao navegador.
O serviço usa `APISourceAdapter` para autenticação, retries e rate limiting,
normaliza a resposta em DataFrames e registra os datasets numa conexão DuckDB
em memória isolada por usuário e fonte. O caminho Live não instancia DataMat
nem abre MySQL. A conexão MySQL e suas rotas atuais permanecem independentes.

## Contrato

- `POST /v1/openapi/preview`: `{spec_text? , spec_url?}` → `{spec, operations}`.
- `POST /v1/sources`: `{name, base_url, spec, auth, datasets}` → fonte criada.
- `GET /v1/sources`: fontes do usuário autenticado pelo proxy.
- `GET /v1/sources/{id}/endpoints`: operações HTTP documentadas.
- `POST /v1/sources/{id}/datasets`: configura uma operação GET já importada como dataset SQL.
- `POST /v1/sources/{id}/auto-map`: prepara em lote GETs ainda não mapeados quando a resposta JSON e a paginação estão suficientemente documentadas.
- `POST /v1/sources/{id}/sync`: compara versões e mantém datasets configurados.
- `POST /v1/sources/{id}/execute`: `{sql, reuse?, parameters?}` → `execution_id`.
- `GET /v1/executions/{id}`: status, resultado, estatísticas de coleta e erros.
- `POST /v1/executions/{id}/cancel`: solicita cancelamento.
- `DELETE /v1/sources/{id}/session`: elimina os DataFrames temporários.

`datasets` associa explicitamente cada nome SQL a uma operação GET e configura
`data_path` e paginação. Sem configuração suficiente o serviço rejeita a
consulta, em vez de retornar dados parciais. O SQL só pode ler datasets
cadastrados. URLs de documentação e API devem ser HTTPS públicas.

O catálogo local é JSON; chaves de API são criptografadas com
`LIVE_API_INTERNAL_KEY`. Outros segredos podem ser referências a variáveis de
ambiente lidas apenas no processo Python. Sessões e DataFrames expiram
após inatividade; o catálogo não contém dados extraídos.
O FastAPI carrega o `.env` global já usado pelo framework e depois `.env.live`.
Variáveis específicas de tenant devem ter nomes distintos e estar disponíveis
nesses arquivos ou no processo; o carregador de `.env` de tenant dos jobs ETL
altera o ambiente global e não é usado no serviço concorrente.

## Arquivos e dependências

`core/live_api/catalog.py` valida URLs, importa OpenAPI 3.0/3.1 e Swagger 2.0,
resolve referências internas, monta o catálogo e guarda fontes por usuário.
`core/live_api/service.py` planeja SELECTs com SQLGlot, coleta via
`APISourceAdapter`, normaliza com Pandas e executa no DuckDB em memória.
`core/live_api/app.py` expõe o contrato FastAPI. O único ajuste no adapter
existente é aceitar `base_url` diretamente, preservando a variável de ambiente
usada pelos jobs ETL. `requirements-live.txt` instala as dependências do novo
serviço sem instalar as bibliotecas opcionais dos pipelines tradicionais.

No Portal, `src/app/api/sql/live/[...path]/route.ts` é o proxy autenticado;
`src/app/api/sql/execute/route.ts` seleciona o executor pela conexão `api:`;
`Sidebar/ImportApiDialog.tsx` importa e configura operações; `Sidebar.tsx`
exibe os endpoints; `SqlWorkbenchContext.tsx` acompanha execuções assíncronas
e alimenta o grid existente. O executor MySQL não foi alterado.

## Configuração e início no Windows

Abra PowerShell na raiz do repositório `_PY`:

```powershell
py -3.13 -m venv .venv-live
.\.venv-live\Scripts\python.exe -m pip install -r requirements-live.txt
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$key = [BitConverter]::ToString($bytes).Replace('-', '')
Add-Content -LiteralPath .env.live -Value "LIVE_API_INTERNAL_KEY=$key"
.\.venv-live\Scripts\python.exe -m uvicorn core.live_api.app:app --host 127.0.0.1 --port 8002 --workers 1
```

Guarde o mesmo valor de `$key` em `Portal-DataMat/.env.local` sem apagar as
variáveis Firebase/MySQL já configuradas. Em outro PowerShell, na raiz do
Portal:

```powershell
Add-Content -LiteralPath .env.local -Value 'LIVE_API_URL=http://127.0.0.1:8002'
Add-Content -LiteralPath .env.local -Value 'LIVE_API_INTERNAL_KEY=COLE_A_MESMA_CHAVE'
npm run dev
```

No checkout local já existente do Portal, use o `node_modules` atual; não
rode `npm ci` sobre alterações locais de `package.json`/`package-lock.json`
sem revisá-las. O Portal fica em `http://localhost:3000`; o FastAPI só escuta em
`127.0.0.1:8002`. Os dois processos precisam usar a mesma chave. Para
encerrá-los, pressione `Ctrl+C` em cada terminal. `LIVE_API_CATALOG_DIR`
é opcional e define o diretório do catálogo (padrão `.live_api/`).

## Importar e consultar

No Workbench, clique **Adicionar conexão → API REST · DuckDB**. Informe nome,
tenant, URL base da API e URL HTTPS da especificação ou arquivo JSON/YAML.
Clique **Analisar documentação**. A lista de importação mostra somente GETs.
GETs com resposta JSON e sem paginação ambígua são pré-selecionados com nomes
SQL derivados da rota e caminho de registros inferido quando há uma única lista.
Revise a seleção; operações com parâmetros ou paginação ambíguos exigem ajuste
manual. Para cada operação que ajustar, dê um nome SQL único e informe o caminho da lista na resposta
(por exemplo `data.items`) e escolha a paginação. Uma operação sem paginação
deve ser marcada **Sem paginação** somente se seu contrato confirmar que a
resposta representa o conjunto completo. Para paginação por página, informe
os nomes dos parâmetros e o tamanho; use `total_path` ou `has_more_path`
quando a API os fornecer. Cadastre a fonte.

Para uma API Key, cadastre no diálogo apenas o **nome** da variável de
ambiente, por exemplo `GESTAOCLICK_API_KEY`, e o nome do header. Defina o
valor real somente em `_PY/.env.live`:

```text
GESTAOCLICK_API_KEY=valor_real_aqui
```

Reinicie o FastAPI após alterar `.env.live`. Nunca insira a chave no Portal,
na especificação ou no Git. Basic Auth usa duas variáveis de ambiente, uma
para usuário e outra para senha. OAuth2 pode ser configurado pelo contrato
HTTP usando apenas referências a variáveis de ambiente; o diálogo inicial
expõe None, API Key e Basic Auth.

Expanda a fonte e depois o grupo de rota, como `store`, na barra lateral. A
árvore mostra todos os GETs da especificação importada. Se um GET ainda não
foi configurado, a documentação não permitiu inferir uma resposta tabular ou
paginação com segurança. Nesse caso, clique nele para fornecer os detalhes que
faltam. GETs compatíveis de fontes importadas em versões anteriores são
configurados automaticamente ao carregar a lista de fontes. O Workbench abre
`SELECT * FROM nome_dataset;`.
Parâmetros obrigatórios de path/query aparecem no `WHERE` inicial com valor
vazio. Substitua `''` pelo valor real no próprio editor, por exemplo
`WHERE status = 'available'`; um valor vazio é recusado. Predicados de
igualdade literal sobre parâmetros documentados são enviados à API e também
permanecem no SQL para que o DuckDB confira o resultado. Predicados compostos
com `OR` e mapeamentos ambíguos não são enviados à API.
O editor usa autocomplete das tabelas e campos documentados. Consultas como
estas são locais ao DuckDB, depois de uma coleta completa:

```sql
SELECT * FROM clientes WHERE id = 123;
SELECT cliente_id, COUNT(*) AS total FROM vendas GROUP BY cliente_id;
SELECT c.id, COUNT(v.id) AS total
FROM clientes c LEFT JOIN vendas v ON v.cliente_id = c.id
GROUP BY c.id;
```

Os nomes das tabelas/colunas são exemplos; use os nomes efetivamente
configurados e retornados pela API. `WHERE` é sempre aplicado pelo DuckDB.
Filtros em colunas sem parâmetro HTTP documentado permanecem apenas locais.
Use a operação de detalhe como dataset próprio para `/recurso/{id}`. `LIMIT` limita o resultado SQL,
sem reduzir a coleta necessária para JOIN, GROUP BY ou ORDER BY.

Marque **Reutilizar dados da sessão** para reaproveitar datasets já coletados
da mesma fonte e usuário. Desmarque para buscar dados atualizados. O botão
**Encerrar sessão** remove esse cache em memória. **Sincronizar** aceita uma
nova URL OpenAPI e conserva os mapeamentos; se uma operação mapeada sumir,
o serviço recusa a sincronização para evitar uma fonte quebrada.
O progresso de páginas e registros aparece na aba **Messages** do Workbench.

## Limites e segurança

- URLs da API e da documentação exigem HTTPS e resolução pública. Não são
  seguidos redirecionamentos. Referências `$ref` externas são recusadas.
- Uma resposta HTTP pode ter até 8 MB; a especificação, 2 MB. Por dataset,
  o padrão permite 20 páginas, 50 mil registros e 100 MB de DataFrame.
  Uma execução inteira permite até 40 páginas lógicas e 100 MB de DataFrames;
  retries podem elevar as tentativas HTTP a até três por página.
  Resultado SQL permite até 10 mil linhas; DuckDB usa limite de 256 MB.
- Uma execução tem orçamento de 90 segundos e até quatro workers no processo.
  Há no máximo duas execuções simultâneas por usuário e 20 no serviço.
  Uma coleta interrompida falha inteira, sem devolver linhas parciais.
- Sessões expiram após 30 minutos de inatividade e só são gravadas em memória
  quando o usuário seleciona reutilização. Execute Uvicorn com **um** worker.
- Somente um SELECT é aceito. O parser SQLGlot valida datasets e funções;
  comandos de escrita, extensão e arquivo são rejeitados. O DuckDB tem
  acesso externo desabilitado.
- Uma conexão API não usa MySQL. O SQL da conexão MySQL continua com sintaxe
  e funções MySQL; Live SQL usa a sintaxe do DuckDB.

Paginação por cursor/next-link, pushdown SQL de predicados, cache Parquet,
Postman Collections, refinamento de estimativas de custo e editor visual de
OAuth2 ainda não foram implementados. A paginação `page` sem indicador de
total usa página curta como fim; configure `total_path`/`has_more_path` quando
disponível. A primeira versão não garante que uma API sem paginação declarada
não imponha truncamento oculto; essa decisão depende do contrato da fonte.

## Testes

```powershell
# Na raiz de _PY, após instalar requirements-live.txt
.\.venv-live\Scripts\python.exe -m unittest core.tests.test_live_api -v
# Na raiz de Portal-DataMat
npm run build
npm run lint
```

Os testes do Live API usam fixtures sintéticas isoladas. A validação real
executada durante o desenvolvimento importou o OpenAPI da Swagger Petstore
em `https://petstore3.swagger.io/api/v3/openapi.json`, coletou 33 pets do
GET `/pet/findByStatus?status=available` e executou um SELECT filtrado no
DuckDB, retornando cinco linhas. Essa API pública pode mudar os dados.
O fluxo completo no navegador depende das credenciais Firebase do Portal.
