# Convenções (padrão Elastic)

A plataforma segue as convenções de API do Elasticsearch em todo lugar onde elas se aplicam: quem já usa Elastic, Kibana ou as APIs dele encontra as mesmas regras.

## Datas relativas (date math)

Valem nos parâmetros e no valor inicial dos conectores e nas janelas de tempo:

| Expressão | Significado |
| --- | --- |
| `now` | agora (UTC) |
| `now-1d` | 24 horas atrás |
| `now-1d/d` | meia-noite de ontem (`/d` arredonda para o início do dia) |
| `now/M` | início do mês atual |
| `now-1M/M` | início do mês passado |
| `now/d+8h` | hoje às 8h |
| `2026-01-31\|\|+1M/d` | um mês depois de 31/01, arredondado para o dia (28/02) |

Unidades: `y` ano, `M` mês, `w` semana, `d` dia, `h`/`H` hora, `m` minuto, `s` segundo. Atenção: `M` maiúsculo é mês e `m` minúsculo é minuto.

## Marcadores nos conectores

| Marcador | Vira |
| --- | --- |
| `{watermark}` | a última marca d'água, como chegou da API |
| `{{watermark\|yyyy-MM-dd}}` | a marca d'água no formato indicado |
| `{{now-1d/d}}` | a data relativa, em ISO 8601 UTC (`2026-12-05T00:00:00Z`) |
| `{{now-1h\|epoch_millis}}` | a data em milissegundos desde 1970 (vira número, não texto) |
| `{window_start}` · `{window_end}` | início e fim da janela atual (paginação por janela de tempo) |

Formatos: `epoch_second`, `epoch_millis` ou padrão Java (`yyyy-MM-dd`, `yyyy-MM-dd'T'HH:mm:ss.SSSXXX`).

## Unidades de tempo e tamanho

- Tempo: `500ms`, `30s`, `5m`, `2h`, `1d` (ex.: `timeout` do conector, `window` da janela de tempo, `pit_keep_alive`).
- Tamanho: `512kb`, `500mb`, `2gb`, em potências de 1024 (ex.: tamanho por lote na ingestão de arquivos).

## Vários alvos de uma vez (multi-alvo)

Onde a plataforma aceita uma lista de nomes (endpoints em **Só alguns…**, tabelas da manutenção, índices do Elastic):

| Expressão | Seleciona |
| --- | --- |
| `hosts,vulnerabilidades` | exatamente esses dois |
| `hosts*` | tudo que começa com `hosts` |
| `*,-system.*` | tudo, menos o catálogo `system` |
| `gold.*,-gold.tmp*` | o schema gold, menos as tabelas que começam com `tmp` |

A exclusão (`-`) só afeta o que veio **antes** dela: `gold.tmp*,-gold.tmp1,gold.*` inclui `gold.tmp1` de novo pelo último item. Nomes que começam com `_` ou `.` (ocultos) só entram com curinga se forem citados.

## Agendas (cron)

Além do cron de 5 campos (`0 6 * * 1-5`), toda agenda aceita o cron do Elastic/Quartz, com segundos e `?`: `0 0 6 ? * MON-FRI` é convertido para `0 6 * * 1-5`. Os segundos são ignorados (a menor resolução é 1 minuto).

## Rastreio de requisições

- **Chamadas da plataforma para as APIs**: levam `X-Opaque-Id: lakehouse-connector` (ou o `opaque_id` do conector) e um `traceparent` (padrão W3C). Peça à equipe da ferramenta para procurar esse identificador nos logs dela.
- **Chamadas para a API da plataforma**: mande `X-Opaque-Id` (ex.: o nome do seu script) e, se tiver, um `traceparent`. A resposta devolve os dois, e eles ficam registrados no detalhe de cada evento da auditoria: dá para achar tudo o que um script ou uma requisição fez.

## Números grandes

Inteiros maiores que 2^53 (IDs de alguns sistemas) chegam ao navegador como **texto**, para não perder dígitos (o JavaScript arredonda números grandes). Na tabela Delta eles continuam numéricos.
