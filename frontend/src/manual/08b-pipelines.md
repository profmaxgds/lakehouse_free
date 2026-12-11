# Pipelines declarativos

Um **pipeline** transforma as tabelas brutas (bronze) em tabelas limpas (silver) e indicadores (gold) a partir de um único texto SQL. Você declara **o que** cada tabela deve conter; a plataforma descobre a ordem, executa, valida a qualidade e registra a linhagem. É o equivalente ao *Delta Live Tables* do Databricks, com motor próprio.

Fica em **Ingestão → Pipelines**.

## Criar

1. **Novo pipeline**: nome, catálogo e schema de destino (onde as tabelas do pipeline são criadas).
2. Escreva a definição no editor (o botão **Exemplo** traz um pipeline completo). **Validar** confere a sintaxe, as dependências e mostra o grafo antes de salvar.
3. Escolha os **gatilhos**: agenda (cron), **depois de um conector** (roda quando a ingestão termina com sucesso) ou só manual.
4. Marque **Quarentena** para guardar as linhas descartadas pelas expectativas.

## A definição

```sql
CREATE MATERIALIZED VIEW ativos (
  CONSTRAINT hostname_valido  EXPECT (hostname IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT unidade_conhecida EXPECT (unidade IN ('SP', 'RJ', 'MG'))
)
COMMENT 'um registro por máquina'
KEYS (hostname)
CLUSTER BY (unidade)
AS SELECT lower(name) AS hostname, u_unidade AS unidade, sys_updated_on
   FROM seguranca.bronze_cmdb.cmdb_ci_computer;

CREATE STREAMING TABLE deteccoes AS
SELECT * FROM STREAM(seguranca.bronze_qualys.detections);

CREATE TEMPORARY VIEW criticas AS
SELECT * FROM deteccoes WHERE severity >= 4;

CREATE MATERIALIZED VIEW resumo_unidade AS
SELECT a.unidade, count(*) AS vulnerabilidades_criticas
FROM criticas c JOIN ativos a ON a.hostname = lower(c.hostname)
GROUP BY a.unidade;
```

| Tipo | Como é atualizado |
| --- | --- |
| `MATERIALIZED VIEW` | recalculada a cada execução; com `KEYS (…)`, atualiza por chave (MERGE) em vez de substituir |
| `STREAMING TABLE` | processa **só as linhas novas** da origem marcada com `STREAM(…)`, pela coluna `_ingested_at` (que todo conector grava). Com `KEYS`, aplica as mudanças por chave |
| `TEMPORARY VIEW` | não é gravada: entra como subconsulta em quem a usa |

Nomes sem catálogo e schema (`ativos`, `criticas`) são os datasets do próprio pipeline; nomes completos são tabelas do catálogo.

- `COMMENT` vira a descrição da tabela no catálogo.
- `CLUSTER BY` define as colunas de clusterização: a manutenção diária ordena os arquivos por elas (`ZORDER BY`).

## Expectativas (qualidade de dados)

`CONSTRAINT nome EXPECT (expressão) [ON VIOLATION …]`:

| Ação | O que acontece com as linhas que violam |
| --- | --- |
| (sem ON VIOLATION) | entram na tabela; a violação é só contada (aviso) |
| `DROP ROW` | são descartadas; com quarentena ligada, vão para `<tabela>_quarentena` com a coluna `_expectativas_violadas` |
| `FAIL UPDATE` | o dataset falha e **os que dependem dele não rodam**; o pipeline termina como *parcial* |

Uma linha viola quando a expressão dá **falso ou nulo**. A expressão não pode ter subconsulta.

## O grafo e as execuções

A tela do pipeline mostra o **grafo**: cada caixa é um dataset, com a barra colorida do status da última execução, o número de linhas e a qualidade. Linhas tracejadas indicam leitura em *streaming*. Clique numa caixa para ver:

- a tabela das expectativas (linhas que passaram e que violaram);
- **Atualizar a partir daqui**: roda só aquele dataset e os que dependem dele;
- **Zerar marca d'água** (streaming tables): a próxima execução reprocessa a origem inteira.

A aba **Execuções** lista cada rodada com o log; a aba **Qualidade** mostra a evolução de cada expectativa. **Executar** roda o incremental; **Recalcular tudo** (*full refresh*) recria todas as tabelas do zero.

## Segurança

O pipeline roda com as **permissões do dono**, pelo gateway SQL: GRANTs, filtros de linha e máscaras valem. Só o dono (ou um administrador) altera o pipeline, e toda alteração gera uma versão.

> Os dados de exemplo (Configurações → Dados de exemplo) criam o pipeline `exemplo_vulnerabilidades`, ligado aos conectores de demonstração: bom ponto de partida.
