# Volumes, descoberta e linhagem

O catálogo governa mais do que tabelas: arquivos (volumes e locais externos), a busca por dados e o caminho que cada coluna percorreu (linhagem). É o equivalente ao *Unity Catalog* do Databricks.

## Volumes

Um **volume** é uma pasta de arquivos registrada no catálogo, dentro de um schema: `/Volumes/<catálogo>/<schema>/<volume>/…`. Serve para receber exportações das ferramentas, planilhas e arquivos de referência, com permissão e auditoria.

- **Criar**: em **Dados → Volumes → Novo volume**, ou no SQL: `CREATE VOLUME seguranca.landing.exportacoes COMMENT 'arquivos das ferramentas'`.
- **Usar**: a tela **Volumes** navega pelas pastas, envia arquivos (botão ou arrastando para a lista; até 512 MB por arquivo), baixa e apaga. O mesmo caminho serve como **pasta de origem** na ingestão de arquivos.
- **Listar e remover no SQL**: `SHOW VOLUMES IN seguranca.landing` · `DROP VOLUME seguranca.landing.exportacoes` (remove do catálogo; os arquivos continuam no storage).

| Permissão | Dá direito a |
| --- | --- |
| `READ_VOLUME` | listar e baixar |
| `WRITE_VOLUME` | enviar e apagar |
| `CREATE_VOLUME` (no schema) | criar volumes |

```sql
GRANT READ_VOLUME, WRITE_VOLUME ON VOLUME seguranca.landing.exportacoes TO `time-vulnerabilidades`
```

Como nas tabelas, é preciso também `USE_CATALOG` e `USE_SCHEMA`. Todo envio, download e exclusão fica na auditoria.

## Locais externos

Um **local externo** aponta para uma pasta que já existe no storage (ex.: onde um sistema deposita arquivos): `abfss://contêiner@conta.dfs.core.windows.net/pasta`. Só administradores criam; o acesso é **somente leitura** pela plataforma.

```sql
CREATE EXTERNAL LOCATION exportacoes_qualys URL 'abfss://landing@contalake.dfs.core.windows.net/qualys'
GRANT READ_FILES ON EXTERNAL LOCATION exportacoes_qualys TO `time-vulnerabilidades`
SHOW EXTERNAL LOCATIONS
```

A plataforma lê com a identidade do servidor: ninguém recebe a chave do storage.

## Descobrir dados

O botão **Descobrir dados** no catálogo abre a busca. Ela procura no **nome**, na **descrição**, nas **tags** e nos **nomes e descrições das colunas** (ex.: buscar `cvss` acha toda tabela com uma coluna de CVSS). Os resultados vêm ordenados por relevância e por **uso**: quantas consultas citaram a tabela nos últimos 30 dias. Só aparecem tabelas que você pode ler.

**Selos**: o dono da tabela marca em **Selo e clusterização**:

| Selo | Significado |
| --- | --- |
| ✔ certificada | fonte oficial; sobe no ranking da busca |
| ⚠ obsoleta | não use em coisas novas; desce no ranking |

## Linhagem

A aba **Linhagem** de uma tabela mostra de onde ela vem (à esquerda) e para onde vai (à direita), até 6 níveis. A plataforma registra a linhagem sozinha quando a tabela é criada ou atualizada por:

- SQL (`CREATE TABLE … AS SELECT`, `INSERT … SELECT`, `MERGE`, `CREATE VIEW`);
- pipelines (inclusive através das views temporárias);
- conectores (a origem aparece como `api:conector/endpoint`, `files:pasta` ou `events:tópico`).

A linhagem é **por coluna**: escolha uma coluna para ver exatamente de qual coluna de origem ela vem, mesmo através de CTEs e subconsultas. Tabelas que você não pode ler aparecem como **restrita**, sem o nome.

## Impacto

A aba **Impacto** responde "o que quebra se eu mudar ou apagar esta tabela (ou esta coluna)?": tabelas derivadas (em cascata), painéis, métricas, conjuntos do Power BI, consultas salvas e pipelines que a usam. Consulte antes de renomear ou remover colunas.

## Tabelas de sistema

A cada hora, a plataforma exporta para o catálogo `system`:

| Tabela | Conteúdo |
| --- | --- |
| `system.access.query_history` | consultas (SQL, notebooks, painéis), com usuário, duração e tabelas citadas |
| `system.lineage.table_lineage` | a linhagem atual, tabela e coluna |
| `system.ingestion.connector_runs` | execuções dos conectores (90 dias) |
| `system.ingestion.pipeline_runs` | execuções dos pipelines (90 dias) |
| `system.ingestion.files` | manifesto da ingestão de arquivos |
| `system.information.tables` | inventário do catálogo (dono, selo, origem) |

Com elas dá para montar painéis de uso ("tabelas mais consultadas", "conectores que mais falham"). O acesso ao catálogo `system` segue os GRANTs normais: por padrão só administradores leem; para a equipe de auditoria, conceda `USE_CATALOG`, `USE_SCHEMA` e `SELECT` ao grupo dela.
