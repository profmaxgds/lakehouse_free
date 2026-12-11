# Conectores de API

Um conector busca dados de uma API e grava em tabelas do catálogo. Cada **endpoint** do conector (ex.: hosts, vulnerabilidades) vira **uma tabela**.

## Criar um conector em 6 passos

1. **Conectores de API → Novo conector**.
2. Aba **Geral e destino**:
   - **Modelo**: escolha a ferramenta (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, ServiceNow, Red Hat Insights, BigFix ou "API REST genérica"). O modelo preenche autenticação, endpoints, paginação, incremental e modo de gravação.
   - **Nome** e **descrição**.
   - **Credencial do cofre**: a credencial com a chave ou senha da API (crie antes em Cofres e credenciais). O modelo indica o tipo esperado.
   - **Destino**: catálogo, schema (criado sozinho se não existir) e um prefixo opcional para as tabelas.
   - **Modo de gravação padrão**, **agenda** e **ativo**.
3. Aba **API e endpoints**: troque a **URL base** pela do seu tenant (ex.: `https://SUA-INSTANCIA.service-now.com`) e revise os endpoints.
4. Clique em **Testar conexão**: a plataforma chama a API e mostra até 10 registros de amostra. **Nada é gravado no teste.**
5. **Salvar**. Cada salvamento cria uma nova **versão** do conector.
6. **Executar** na lista, ou espere a agenda.

## Modelos prontos

| Modelo | Autenticação | Endpoints → tabelas | Gravação recomendada |
| --- | --- | --- | --- |
| Tanium (Gateway GraphQL) | token no header `session` | endpoints | atualizar por `node_id` |
| Qualys VMDR | Básica (usuário e senha) + header `X-Requested-With` | hosts, detections, knowledge_base | hosts e detections: atualizar por `id`; knowledge base: substituir |
| CrowdStrike Falcon | OAuth2 client credentials | hosts (em duas etapas), vulnerabilities (Spotlight) | hosts: atualizar por `device_id`; vulnerabilidades: foto diária |
| Microsoft Defender for Endpoint | Entra ID (tenant, client id, secret) | machines, machine_vulnerabilities, software | machines: atualizar por `id`; vulnerabilidades: foto diária; software: substituir |
| Trend Micro Vision One | Bearer token | endpoints | atualizar por `agentguid` |
| ServiceNow CMDB | Básica | cmdb_ci_computer, cmdb_ci_server | atualizar por `sys_id` (incremental por `sys_updated_on`) |
| Red Hat Insights | OAuth2 client credentials | hosts | atualizar por `id` |
| HCL BigFix | Básica (XML, consulta "relevance") | computers | foto diária |
| API REST genérica | API key | um exemplo para adaptar | acrescentar |

São **30 modelos em 10 categorias**. No campo **Modelo** eles aparecem agrupados por categoria e, ao escolher um, a caixa **Padrão da API** resume as regras daquela ferramenta (autenticação, paginação, limites). Os de segurança estão no capítulo **Integrações de segurança e padrões de cada ferramenta**.

> Os modelos seguem a documentação pública de cada fornecedor. Versões de API mudam: sempre **teste** antes de ativar e ajuste caminhos e campos se precisar.

## Autenticação

Os campos **não secretos** (URLs, nome do header, escopo) ficam no conector. Os **secretos** (chave, senha, client secret, chave privada) ficam só na **credencial do cofre** e são lidos na hora da execução.

| Tipo | Campos no conector | Campos na credencial | Como é enviado |
| --- | --- | --- | --- |
| Sem autenticação | — | — | — |
| API key | nome do header (ex.: `X-Api-Key`, `session`), prefixo (ex.: `Bearer `), onde enviar (header ou query) | `api_key` | header ou parâmetro com a chave |
| Básica | — | `username`, `password` | `Authorization: Basic …` |
| Bearer token fixo | — | `token` | `Authorization: Bearer …` |
| OAuth2 client credentials | URL do token, escopo, audience, envio do client (corpo ou básica) | `client_id`, `client_secret` | pede um token e o renova sozinho antes de vencer |
| Microsoft Entra ID | tenant (ou na credencial), escopo | `tenant_id`, `client_id`, `client_secret` | token do Entra ID (Defender, Graph) |
| JWT assinado | algoritmo (RS256/HS256), iss, sub, aud, validade, URL de troca (opcional) | `private_key` (RS256) ou `secret` (HS256), `key_id` opcional | assina um JWT a cada chamada, ou troca o JWT por um token |
| Login de sessão | URL de login, caminho do token na resposta, header da sessão | `username`, `password` ou `api_key` | faz login, guarda o token de sessão e renova |
| Cabeçalhos com segredos | um JSON de cabeçalhos com `{campo}` (ex.: `{"X-ApiKeys": "accessKey={access_key}; secretKey={secret_key}"}`) | os campos usados no modelo | monta os cabeçalhos a cada chamada (Tenable, Wiz, Proofpoint) |
| Cortex XDR (avançada) | — | `key_id`, `api_key` | nonce + horário + hash SHA-256 a cada chamada |
| Cisco Duo (HMAC) | — | `integration_key`, `secret_key` | assina cada requisição (HMAC-SHA512 sobre data, método, host, caminho e parâmetros) |
| AWS Signature V4 | região e serviço (ex.: `us-east-1`, `securityhub`) | `access_key_id`, `secret_access_key`, `session_token` (opcional) | assina cada requisição como o SDK da AWS |

Se a API responder **401**, o conector renova o token e tenta de novo uma vez.

## Endpoints

Cada endpoint tem:

| Campo | Para que serve | Exemplo |
| --- | --- | --- |
| Nome | identifica o endpoint e a marca d'água | `hosts` |
| Método | GET ou POST | `GET` |
| Caminho | parte da URL depois da URL base | `/api/now/table/cmdb_ci_computer` |
| Tabela de destino | nome da tabela (vazio = nome do endpoint) | `cmdb_ci_computer` |
| Caminho dos registros | onde está a lista de registros na resposta | `result`, `data`, `value`, `resources` |
| Formato | JSON ou XML (Qualys e BigFix usam XML) | `xml` |
| Paginação | como pedir as próximas páginas (veja abaixo) | Offset + limit |
| Modo de gravação | como gravar (veja **Modos de gravação**) | Atualizar por chave |
| Chaves para atualizar | colunas que identificam o registro (no modo atualizar) | `sys_id` |
| Incremental | campo de data e parâmetro da API para trazer só o que mudou | `sys_updated_on` |
| Parâmetros de consulta | parâmetros fixos da URL (JSON) | `{"sysparm_limit": 1000}` |

O **caminho** usa pontos para entrar em objetos: `data.endpoints.edges` significa "dentro de data, dentro de endpoints, a lista edges". Chaves que já têm ponto, como `@odata.nextLink`, também funcionam.

## Paginação

| Tipo | Como funciona | Campos | Exemplo de API |
| --- | --- | --- | --- |
| Sem paginação | uma chamada só | — | knowledge base |
| Offset + limit | pede `offset=0,100,200…` até vir menos que o tamanho da página | parâmetro de offset, de limit, tamanho | ServiceNow (`sysparm_offset`) |
| Número da página | pede `page=1,2,3…` | parâmetro da página, do tamanho, tamanho, primeira página | Red Hat Insights |
| Cursor | a resposta traz um token para a próxima página | parâmetro do cursor, caminho do próximo cursor, "cursor no corpo" para GraphQL | CrowdStrike, Tanium |
| Próxima URL | a resposta traz a URL completa da próxima página | caminho da próxima URL | Defender (`@odata.nextLink`), Qualys (`WARNING.URL`) |
| Header Link | a próxima página vem no cabeçalho `Link: <…>; rel="next"` | — | GitHub e similares |
| search_after (Elastic) | ordena por campos fixos e manda os valores do último registro; abre um **PIT** (ponto no tempo) para a leitura ser consistente e o fecha no fim | `sort`, `pit_keep_alive` | Elastic Security / Elasticsearch |
| Janela de tempo | divide o período em janelas (ex.: 120 dias no NVD) e pagina dentro de cada uma; a marca d'água vira o fim da última janela | `window`, `start_param`, `end_param`, `format` | NVD, Okta System Log |
| Exportação assíncrona | pede a exportação, consulta o status até ficar pronta e baixa os pedaços | `request`, `status`, `chunk` | Tenable VM, Rapid7 |

O **offset** também aceita `end_param` (APIs que pedem início e fim, como o Cortex XDR `search_from`/`search_to`), e cursores que chegam como lista são unidos. Respostas em colunas (`columns_path` + `rows_path`, como o Sentinel e o Azure Resource Graph) viram linhas normais; `unwrap` tira um envelope; a **descoberta** faz uma primeira chamada para achar a URL regional e cabeçalhos (Sophos Central).

## Incremental (marca d'água)

Para não baixar tudo a cada execução:

- **Campo**: o campo do registro que indica a última alteração (ex.: `modified_timestamp`). O maior valor recebido vira a **marca d'água**.
- **Parâmetro**: o parâmetro da API que filtra por data (ex.: `filter`, `sysparm_query`).
- **Modelo do valor**: como montar o filtro, com `{watermark}` no lugar da data. Ex.: `modified_timestamp:>'{watermark}'`.
- **Valor inicial**: de onde começar na primeira vez (vazio = tudo). Aceita data relativa no padrão do Elastic: `now-30d/d` (meia-noite de 30 dias atrás).
- O modelo aceita formatos: `{{watermark|yyyy-MM-dd'T'HH:mm:ss}}`, `{{now-1d/d|epoch_millis}}`, `{window_start}`/`{window_end}`. Detalhes em **Convenções (padrão Elastic)**.

A marca d'água só é usada nos modos **acrescentar** e **atualizar por chave**. Veja **Modos de gravação e incremental** para editar, zerar ou fazer carga completa.

## Recursos avançados (aba Avançado (JSON))

A aba mostra a configuração completa. Use para:

| Chave | Para que serve |
| --- | --- |
| `detail` | **duas etapas**: o endpoint devolve só IDs e a plataforma busca os detalhes em lotes (ex.: CrowdStrike: `devices-scroll` → `entities/devices`) |
| `body` | corpo da requisição POST (ex.: a consulta GraphQL do Tanium) |
| `headers` | cabeçalhos extras para todas as chamadas |
| `flatten_level` | quantos níveis de objetos viram colunas (padrão 1; 0 = só o primeiro nível) |
| `merge_keys` | chaves padrão do conector para o modo atualizar |
| `max_pages`, `max_retries`, `timeout`, `verify_ssl` | limites e TLS |
| `rate_limit_per_min` | máximo de chamadas por minuto (respeite o limite da ferramenta) |

## Resiliência

- **429 (limite)** e **erros 5xx**: espera e tenta de novo (até 5 vezes), respeitando `Retry-After` (em segundos ou data HTTP), `X-RateLimit-Reset`, `X-Rate-Limit-Reset` e `RateLimit-Reset`.
- **Limite preventivo**: quando a API avisa que restam 0 chamadas (`X-RateLimit-Remaining: 0`), o conector espera o reset **antes** de levar um 429.
- **Falha de rede**: tenta de novo com espera crescente. Uma requisição que **não é idempotente** (POST que cria algo, como pedir uma exportação) não é repetida se a resposta não chegou: evita pedidos duplicados. Endpoints POST de busca podem marcar `"idempotent": true`.
- **Rastreio**: toda chamada leva `X-Opaque-Id: lakehouse-connector` (ou o `opaque_id` do conector) e um `traceparent` (W3C), para a equipe da ferramenta achar as chamadas da plataforma nos logs dela.
- **Executar só alguns endpoints**: o botão **Só alguns…** aceita a sintaxe multi-alvo: `hosts*,-hosts_antigos`.
- **Retomada**: cada página é salva no storage antes de ir para a tabela, e uma falha continua da última página salva, sem chamar a API de novo nem duplicar. Veja **Execução das ingestões**.
- O extrator guarda na memória só a página atual: uma API com milhões de registros não estoura a memória.

## Executar, acompanhar e corrigir

- **Executar** na lista roda o incremental. Na aba **Gravação e incremental** há também **Carga completa**.
- **Execuções** mostra cada rodada: status, quem pediu, início, fim, registros, páginas, o progresso ao vivo e os botões **Pausar**, **Continuar**, **Cancelar**, **Retomar do checkpoint** e **Reprocessar**. **Detalhes** abre o checkpoint de cada endpoint e o **Log**.
- A marca d'água de um endpoint só anda depois que tudo dele foi gravado na tabela.
- A aba **Execução** define memória e CPU do extrator, o tamanho de cada carga, quantas execuções da mesma ferramenta rodam juntas e quantos dias as páginas brutas ficam guardadas.

## Versões

Toda alteração salva cria uma versão (v1, v2…), com autor e data. Na aba **Versões**, **Reverter para esta** volta a configuração de uma versão anterior (e cria uma nova versão com ela).

## Como os dados chegam na tabela

Cada registro da API vira uma linha:

- campos simples viram colunas com o tipo certo (número, texto, verdadeiro/falso);
- objetos aninhados viram colunas com `_` (ex.: `os.name` → `os_name`);
- listas e objetos mais profundos ficam como texto JSON;
- nomes de colunas são limpos (minúsculas, sem espaços nem pontos);
- colunas extras de controle:

| Coluna | Conteúdo |
| --- | --- |
| `_source` | nome do conector |
| `_stream` | nome do endpoint |
| `_batch_id` | identificador da execução |
| `_ingested_at` | data e hora em que a linha chegou |
| `_raw` | o JSON original completo do registro |
| `_snapshot_date` | só no modo foto diária: o dia da foto |
