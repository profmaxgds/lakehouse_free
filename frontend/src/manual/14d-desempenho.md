# Desempenho

A tela **Administração → Desempenho** reúne o acelerador nativo do Spark, o comparativo de consultas e a manutenção das tabelas.

## Acelerador nativo (experimental)

O Databricks acelera consultas com o **Photon**, que é proprietário. A alternativa aberta são aceleradores que trocam operadores do Spark por versões nativas vetorizadas:

| Acelerador | Motor | Situação |
| --- | --- | --- |
| **DataFusion Comet** (Apache) | Rust (Apache DataFusion) | jar publicado no Maven Central para Spark 4.0; instalado pela própria imagem |
| **Gluten + Velox** (Apache, incubação) | C++ (Velox, da Meta) | informe a URL de um pacote compatível com Spark 4.0 |

O que o acelerador não souber executar volta sozinho para o Spark normal: o resultado é o mesmo, muda só o tempo. Ganho típico em consultas analíticas (varredura de Parquet, filtros, agregações, joins): **1,5× a 3×**. Consultas pequenas podem não ganhar nada.

### Ligar

No arquivo `.env` do servidor:

```
LAKE_ACCELERATOR_BUILD=comet        # ou gluten (com LAKE_GLUTEN_JAR_URL=...)
```

e rode `./iniciar.sh atualizar` (a imagem do Spark é reconstruída). Para desligar sem reconstruir: `LAKE_ACCELERATOR=off` e `./iniciar.sh atualizar`. A memória fora do heap usada pelo acelerador é ajustável em `LAKE_ACCELERATOR_OFFHEAP` (padrão `2g` por executor).

> É **experimental**: compare as consultas importantes nesta tela antes de deixar ligado em produção.

### Comparar uma consulta

Cole uma consulta de leitura e clique em **Comparar Spark × acelerado**. A plataforma:

1. confere suas permissões (a consulta passa pelo gateway, como no Editor SQL);
2. roda uma vez para aquecer e depois *n* vezes com o acelerador **desligado** e *n* vezes **ligado**, na mesma sessão;
3. descarta o resultado (não trafega pela rede) e mostra a mediana de cada modo, o ganho (ex.: **2,1×**) e quantos operadores do plano viraram nativos;
4. lista os operadores que **ficaram no Spark**, para saber o que limitou o ganho.

Sem acelerador instalado, a tela mede só o Spark padrão (útil para comparar duas versões de uma consulta).

## Manutenção diária

Todo dia às 2h o orquestrador faz, em cada tabela Delta selecionada:

- **OPTIMIZE**: junta arquivos pequenos (comuns em conectores que gravam com frequência). Se a tabela tiver **colunas de clusterização**, ordena os dados por elas (`ZORDER BY`): consultas que filtram por essas colunas pulam a maior parte dos arquivos.
- **VACUUM**: apaga arquivos que saíram da tabela há mais tempo que a retenção. A viagem no tempo (`VERSION AS OF`) só alcança até esse limite.

| Configuração | Padrão | Observação |
| --- | --- | --- |
| Tabelas | `*,-system.*` | sintaxe multi-alvo (veja **Convenções**) |
| Retenção do VACUUM | 168 horas (7 dias) | menos que isso é recusado: leituras em andamento poderiam quebrar |
| ZORDER | ligado | usa as colunas de clusterização |

**Colunas de clusterização** se definem no catálogo (botão **Selo e clusterização** da tabela, até 4 colunas) ou com `CLUSTER BY (…)` num pipeline. Escolha as colunas mais usadas em filtros e joins (ex.: `unidade`, `hostname`, data).

A lista embaixo da configuração mostra quais tabelas entram na próxima manutenção e com quais colunas.
