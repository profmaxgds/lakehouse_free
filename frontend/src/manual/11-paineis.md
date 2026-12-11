# Painéis, métricas e alertas

Os painéis mostram indicadores e gráficos montados sobre as tabelas (normalmente as gold). **Cada pessoa vê o painel com as permissões dela**: se a Ana só pode ver a unidade SP, todos os números do painel dela consideram só SP.

## Métricas (camada semântica)

Uma **métrica** é um indicador definido **uma única vez** e reaproveitado em qualquer painel. Assim, "Cobertura de EDR" tem a mesma fórmula em todo lugar.

**Painéis → Métricas → Nova métrica**:

| Campo | Exemplo |
| --- | --- |
| Identificador | `cobertura_edr` |
| Rótulo | Cobertura de EDR |
| Formato | percentual |
| SQL | `SELECT avg(CASE WHEN tem_edr THEN 1 ELSE 0 END) AS value FROM seguranca.gold.ativo_360` |

O SQL deve devolver uma coluna chamada **`value`**.

## Criar um painel

1. **Painéis → Novo painel**, dê um nome.
2. **Editar → + Widget**.
3. Escolha o **tipo**, dê um **título** e defina a origem: **SQL** próprio ou uma **Métrica**.
4. **Pré-visualizar** para conferir; **Aplicar** para salvar.
5. Ajuste a posição: **coluna** (0 a 11), **linha**, **largura** (1 a 12) e **altura**. O painel tem 12 colunas de largura.
6. **Concluir edição**.

## Tipos de widget e formato dos dados

| Tipo | O SQL deve devolver | Exemplo |
| --- | --- | --- |
| **Número (KPI)** | uma coluna `value` (e, se quiser, `previous` para mostrar a variação) | `SELECT count(*) AS value FROM ...` |
| **Linha / Área** | 1ª coluna = eixo (data, mês), demais = séries | `SELECT mes, abertas, corrigidas FROM ...` |
| **Barras / Barras horizontais** | 1ª coluna = categoria, demais = séries | `SELECT unidade, count(*) FROM ... GROUP BY unidade` |
| **Barras empilhadas** | igual às barras; as séries se somam | `SELECT unidade, com_edr, sem_edr FROM ...` |
| **Rosca** | nome e valor | `SELECT severidade, count(*) FROM ... GROUP BY 1` |
| **Medidor** | um valor (opções: mínimo, máximo, sufixo como `%`) | `SELECT round(avg(risco), 1) FROM ...` |
| **Mapa de calor** | três colunas: eixo X, eixo Y, valor | `SELECT unidade, criticidade, avg(risco) FROM ... GROUP BY 1, 2` |
| **Tabela** | qualquer consulta | `SELECT hostname, risco FROM ... ORDER BY risco DESC LIMIT 20` |
| **Texto** | (sem SQL) um texto livre | observações, legenda |

Formatos do KPI: número, **percentual** (valores de 0 a 1 viram %) e **moeda (R$)**.

## Filtros globais

Em **Filtros e compartilhamento**, crie filtros (nome, rótulo e valor padrão). No SQL dos widgets, use `{{nome}}`:

```sql
SELECT hostname, cvss FROM seguranca.gold.vulnerabilidades_abertas
WHERE prioridade = {{prioridade}}
```

Quem vê o painel digita o valor no topo e clica em **Aplicar**. O valor entra sempre como texto entre aspas e escapado (não dá para "injetar" SQL). Filtro vazio vira `NULL`.

## Compartilhar

**Filtros e compartilhamento → Compartilhar com grupos**. Quem está nesses grupos vê o painel na lista. Só o dono e os administradores editam.

O **Leitor de relatórios** vê painéis compartilhados, mas não tem Editor SQL nem notebooks.

## Alertas

**Painéis → Alertas → Novo alerta**:

| Campo | Exemplo |
| --- | --- |
| Nome | Cobertura de EDR abaixo de 90% |
| SQL (deve devolver `value`) | `SELECT avg(CASE WHEN tem_edr THEN 1 ELSE 0 END)*100 AS value FROM seguranca.gold.ativo_360` |
| Condição | `<` 90 |
| Canal | Teams ou e-mail |
| Destino | e-mails separados por vírgula; para Teams, vazio = webhook padrão (Configurações → Notificações) |
| Agenda | `*/15 * * * *` (a cada 15 minutos) |

O orquestrador avalia o alerta na agenda e **avisa quando o estado muda para "disparado"** (não fica repetindo a cada verificação). A lista mostra o estado, o último valor e quando foi verificado. O SQL roda com as permissões do dono do alerta.
