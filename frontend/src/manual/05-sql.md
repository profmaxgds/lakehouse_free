# Editor SQL

O Editor SQL roda **Spark SQL** sobre as tabelas Delta. Toda consulta passa pelo **gateway** da plataforma, que confere suas permissões, aplica filtros de linha e máscaras e registra tudo na auditoria.

## A tela

- **À esquerda**: consultas **Salvas** (suas e as compartilhadas com seus grupos) e o **Histórico** das suas últimas execuções. Clique para carregar no editor.
- **Em cima**: as **abas de consulta**. Cada aba tem seu próprio texto e seu próprio resultado, e todas ficam guardadas no navegador (continuam lá ao voltar).
- **No centro**: o editor, com destaque de sintaxe e sugestões de tabelas e colunas (comece a digitar ou use Ctrl + Espaço; depois de `catalogo.` aparecem os schemas, depois as tabelas, depois as colunas).
- **Embaixo**: o resultado, com número de linhas, tempo e as tabelas usadas.

## Abas de consulta

- **+ Nova consulta** (no topo) ou o **+** no fim das abas abre uma aba em branco. Atalho: **Ctrl/⌘ + Alt + N**.
- **Duplo clique** no nome renomeia; o **×** fecha (se for a última, fica uma aba vazia).
- Clicar numa consulta **salva** (★) ou num item do **histórico** abre numa aba nova, sem apagar o que você estava escrevendo.
- **Salvar** grava a aba como consulta salva; em consultas compartilhadas por outra pessoa, **Salvar como…** cria uma cópia sua. Passe o mouse numa consulta salva sua para ver o **✕** de apagar.

## Executar

- **▶ Executar** ou **Ctrl/⌘ + Enter** roda o conteúdo do editor.
- Se houver um **trecho selecionado**, roda só o trecho. Útil para guardar vários comandos no editor e rodar um de cada vez.
- **Um comando por vez**: `;` separando dois comandos não é aceito (dentro de textos entre aspas, pode).
- O resultado mostra até **5.000 linhas** (ajustável em Configurações → Cluster). Para mais, use **Exportar CSV** ou um conjunto do Power BI.

## Contexto (USE)

Em vez de escrever o nome completo sempre, defina o contexto:

```sql
USE seguranca.gold;
SELECT * FROM ativo_360 LIMIT 10;     -- vale seguranca.gold.ativo_360
```

O contexto atual aparece na barra do editor. Nomes com duas partes (`gold.ativo_360`) usam o catálogo do contexto.

## Ver o resultado como gráfico

Clique em **Gráfico** e escolha o tipo (barras, barras horizontais, linha, área, empilhado, rosca). A **primeira coluna** vira o eixo (categorias) e as **demais**, as séries. Para fixar um gráfico, crie um widget num painel.

## Salvar e compartilhar

**Salvar** pede nome, pasta e, se quiser, grupos com quem compartilhar. Quem está nesses grupos vê a consulta em **Salvas** (e só consegue executar o que as permissões dele permitem).

## Exportar

**Exportar CSV** baixa o resultado completo, separado por `;` e com acentos corretos para abrir no Excel. Toda exportação fica registrada na auditoria.

## Comandos da plataforma

Volumes e locais externos (veja **Volumes, descoberta e linhagem**):

| Comando | O que faz |
| --- | --- |
| `CREATE VOLUME [IF NOT EXISTS] cat.schema.nome [COMMENT '…']` | cria uma pasta governada `/Volumes/cat/schema/nome` |
| `SHOW VOLUMES [IN cat.schema]` · `DROP VOLUME cat.schema.nome` | lista e remove (os arquivos ficam no storage) |
| `CREATE EXTERNAL LOCATION nome URL 'abfss://…'` · `SHOW EXTERNAL LOCATIONS` | registra uma pasta existente do storage (só administradores) |
| `GRANT READ_VOLUME ON VOLUME …` · `GRANT READ_FILES ON EXTERNAL LOCATION …` | permissões de arquivos |


Além do SQL do Spark, o editor entende comandos de governança:

| Comando | O que faz |
| --- | --- |
| `SHOW CATALOGS` | lista os catálogos que você vê |
| `SHOW SCHEMAS IN seguranca` | lista os schemas |
| `SHOW TABLES IN seguranca.gold` | lista tabelas e views |
| `DESCRIBE seguranca.gold.ativo_360` | colunas, tipos e tags |
| `DESCRIBE HISTORY seguranca.gold.ativo_360` | versões da tabela |
| `CREATE CATALOG seguranca COMMENT 'Segurança'` | cria catálogo (administrador) |
| `CREATE SCHEMA seguranca.gold` | cria schema (`CREATE_SCHEMA` no catálogo) |
| `CREATE [OR REPLACE] TABLE c.s.t AS SELECT ...` | cria (ou recria) uma tabela com o resultado |
| `CREATE [OR REPLACE] VIEW c.s.v AS SELECT ...` | cria uma view |
| `INSERT INTO`, `MERGE INTO`, `UPDATE`, `DELETE` | altera dados (perfil com escrita + `MODIFY`) |
| `DROP TABLE c.s.t` | tira do catálogo (dados preservados) |
| `GRANT SELECT ON SCHEMA seguranca.gold TO soc_sp` | concede acesso a um grupo |
| `REVOKE SELECT ON SCHEMA seguranca.gold FROM soc_sp` | retira o acesso |
| `SHOW GRANTS ON TABLE c.s.t` | mostra quem tem acesso |
| `OPTIMIZE c.s.t ZORDER BY (coluna)` | compacta arquivos e acelera filtros por aquela coluna |
| `VACUUM c.s.t` | apaga arquivos antigos que nenhuma versão usa |
| `RESTORE TABLE c.s.t TO VERSION AS OF n` | volta a tabela a uma versão |

## Exemplos práticos

Montar uma tabela silver juntando duas fontes:

```sql
CREATE OR REPLACE TABLE seguranca.silver.ativos AS
SELECT upper(split(hostname, '[.]')[0]) AS hostname, max(last_seen) AS ultimo_contato
FROM seguranca.bronze_crowdstrike.hosts
GROUP BY 1;
```

Atualizar uma tabela gold só com o que mudou (upsert):

```sql
MERGE INTO seguranca.gold.ativo_360 t
USING seguranca.silver.ativos s
ON t.hostname = s.hostname
WHEN MATCHED THEN UPDATE SET t.ultimo_contato = s.ultimo_contato
WHEN NOT MATCHED THEN INSERT (hostname, ultimo_contato) VALUES (s.hostname, s.ultimo_contato);
```

Ler um campo de dentro do JSON original guardado no bronze:

```sql
SELECT get_json_object(_raw, '$.os.name') AS sistema FROM seguranca.bronze_tanium.endpoints;
```

## O que o editor bloqueia (e por quê)

| Situação | Mensagem | O que fazer |
| --- | --- | --- |
| Sem permissão na tabela | "sem permissão SELECT em …" | peça acesso pela aba Acessos da tabela |
| Perfil sem escrita | "seu perfil (analyst) não permite…" | peça ao administrador outro perfil |
| Ler caminho direto do storage (``delta.`abfss://…` ``) | "acesso direto a arquivos… não é permitido" | use o nome do catálogo |
| Dois comandos juntos | "execute um comando por vez" | rode um de cada vez |
