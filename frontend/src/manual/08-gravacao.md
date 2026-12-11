# Modos de gravação e incremental

Esta é uma das decisões mais importantes de cada conector: **o que fazer com os dados que já estão na tabela** quando chega uma nova carga.

## Os quatro modos

| Modo | O que acontece na tabela | Bom para | Cuidado |
| --- | --- | --- | --- |
| **Acrescentar** | as linhas novas são somadas às que já existem | eventos, logs, alertas, detecções com data | sem incremental, cada execução duplica tudo |
| **Atualizar por chave** | quem já existe (mesma chave) é **atualizado**; quem é novo é **inserido**; nada duplica | inventários (hosts, máquinas, CIs do CMDB) | precisa da chave certa |
| **Foto diária** | guarda uma foto completa **por dia**; rodar de novo no mesmo dia substitui só a foto do dia | vulnerabilidades abertas, tendência ao longo do tempo, MTTR | a tabela cresce um dia por vez |
| **Substituir tudo** | a tabela inteira vira a última carga | listas de referência (knowledge base, catálogo de software) | o histórico fica só nas versões Delta |

### Exemplo com os mesmos dados

Dia 1 a API devolve os hosts A e B. Dia 2 devolve A (alterado) e C.

| Modo | Tabela depois do dia 2 |
| --- | --- |
| Acrescentar | A, B, A', C (4 linhas) |
| Atualizar por chave | A', B, C (3 linhas: A foi atualizado) |
| Foto diária | dia 1: A, B · dia 2: A', C |
| Substituir tudo | A', C |

### Qual escolher?

- "Quero sempre o estado atual de cada ativo, sem perder os que não vieram hoje" → **Atualizar por chave**.
- "Quero comparar como estava ontem, semana passada, mês passado" → **Foto diária**.
- "Cada registro é um acontecimento único que nunca muda" → **Acrescentar** (com incremental).
- "É uma lista pequena de referência que a API sempre manda inteira" → **Substituir tudo**.

## Onde configurar

- **Padrão do conector**: aba **Geral e destino → Modo de gravação padrão**.
- **Por endpoint**: aba **API e endpoints → Modo de gravação** em cada endpoint (sobrepõe o padrão).
- **Chaves**: quando o modo é **Atualizar por chave**, aparece o campo **Chaves para atualizar**. Informe a(s) coluna(s) que identificam o registro, separadas por vírgula (ex.: `device_id` ou `sys_id` ou `tenant, id`).

Dica: use **Testar este endpoint** para ver os nomes das colunas exatamente como vão ficar na tabela.

A plataforma **não deixa salvar** um endpoint em "atualizar por chave" sem chave, e se a chave não existir nos dados a execução falha com uma mensagem clara (em vez de duplicar em silêncio). Se a mesma chave aparecer duas vezes num lote, fica a última.

## Incremental e marca d'água

Nos modos **Acrescentar** e **Atualizar por chave**, se o endpoint tem incremental configurado:

1. Na primeira execução, a API devolve tudo (ou a partir do **valor inicial**).
2. O conector guarda o **maior valor** do campo de data recebido: a **marca d'água**.
3. Na próxima execução, pede à API só o que mudou **depois** da marca d'água.

**Foto diária** e **Substituir tudo** sempre trazem tudo (precisam da lista completa) e ignoram a marca d'água.

## Aba "Gravação e incremental"

Em cada conector salvo, essa aba mostra, por endpoint: modo, chaves, campo do incremental e a **marca d'água atual**. Nela você pode:

| Ação | Quando usar |
| --- | --- |
| **Executar incremental** | o normal; é o que as agendas fazem |
| **Carga completa** | ignora a marca d'água **só nesta execução** e busca tudo de novo. Com "atualizar por chave", nada duplica: serve para conferir e corrigir diferenças |
| **Editar a marca d'água** e **Salvar** | reprocessar a partir de uma data. Ex.: troque para `2026-11-01T00:00:00Z` e execute |
| **Zerar** | a próxima execução traz tudo desde o começo |

Toda mudança de marca d'água fica na auditoria (de qual valor para qual).

## Se uma carga vier errada

Como cada execução é uma versão Delta:

```sql
DESCRIBE HISTORY seguranca.bronze_cmdb.cmdb_ci_computer;     -- encontre a versão anterior à carga errada
RESTORE TABLE seguranca.bronze_cmdb.cmdb_ci_computer TO VERSION AS OF 41;
```

Depois ajuste a marca d'água para antes do problema e execute de novo.

## Mudando o modo de uma tabela que já tem dados

- **Acrescentar → Atualizar por chave**: se a tabela já tem duplicadas, limpe antes. Exemplo: `CREATE OR REPLACE TABLE c.s.t AS SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY id ORDER BY _ingested_at DESC) AS rn FROM c.s.t) WHERE rn = 1`, depois remova a coluna `rn` ou crie a nova tabela sem ela.
- **Qualquer modo → Foto diária**: crie uma tabela nova (mude a *tabela de destino*), porque a foto diária usa a partição `_snapshot_date`.
- **Qualquer modo → Substituir tudo**: na próxima execução a tabela é trocada pela carga; o que havia antes continua acessível pelo histórico.

## Mudança de colunas

Se a API passar a mandar campos novos, as colunas entram sozinhas na tabela. Colunas que deixarem de vir ficam vazias nas linhas novas. Para renomear ou mudar tipo, crie uma camada silver com o nome e o tipo que você quer.
