# Execução das ingestões (zona de pouso)

Toda ingestão de API passa por uma **zona de pouso** no storage. Isso vale para todos os conectores de API, pequenos ou grandes: um conector que traz 20 GB do Qualys e um que traz 200 registros do CMDB seguem o mesmo caminho.

## Como funciona

1. **Extrator.** Chama a API página a página. Cada página é salva no storage como NDJSON comprimido (um registro por linha, gzip), em `_landing/connector_<id>/run_<execução>/<endpoint>/page-000001.json.gz`. Logo depois, o PostgreSQL guarda **de onde continuar** (o offset, a página, o cursor, o `search_after`, a janela de tempo ou a exportação em andamento). O extrator guarda na memória só a página atual, nunca a carga toda.
2. **Carregador Spark.** Lê as páginas salvas em paralelo e grava na tabela Delta em **lotes grandes** (padrão 1 GB). Cada página entra na tabela **uma única vez**.
3. **Marca d'água.** Só anda depois que tudo do endpoint foi gravado na tabela.

### Se algo cair no meio

- **Falha da API, da rede ou do Spark:** a execução volta para a fila e tenta de novo em 1, 5 e 15 minutos (3 tentativas, ajustável). Cada tentativa **continua da última página salva**: não chama de novo o que já veio e não duplica linhas.
- **O extrator passou da memória definida:** ele é parado e retomado do checkpoint.
- **O servidor do ingestor caiu:** depois de 2 minutos sem sinal, outro ingestor pega a execução e continua do checkpoint.
- **Um lote caiu no meio da gravação:** as linhas daquele lote são apagadas (pelo `_batch_id`) e o lote é gravado de novo.

### Substituir e foto do dia não deixam a tabela pela metade

Nos modos **Substituir tudo** e **Foto diária**, a tabela só é trocada **no fim**, numa gravação só. Durante a extração (e se ela falhar), quem consulta continua vendo a versão anterior inteira.

Nos modos **Acrescentar** e **Atualizar por chave**, os lotes entram à medida que chegam (a cada `Tamanho de cada carga`). Se você **cancelar** uma execução em Acrescentar, as linhas que ela já gravou nos endpoints não concluídos são removidas.

## Acompanhar e controlar

Em **Ingestão → Execuções** ficam todas as execuções rodando, pausadas e na fila, com:

- progresso: páginas salvas, registros extraídos, já gravados na tabela, volume (original e comprimido), velocidade e previsão de término (com base na última execução completa);
- recursos: memória e CPU reservadas e qual ingestor está com a execução;
- motivo da espera de quem está na fila (vaga do extrator, limite da ferramenta ou horário da próxima tentativa);
- **limite por ferramenta**: quantas execuções de cada ferramenta rodam ao mesmo tempo.

Os mesmos botões aparecem em **Execuções** de cada conector:

| Botão | Quando aparece | O que faz |
| --- | --- | --- |
| **Pausar** | executando | para depois da página atual; o checkpoint fica salvo |
| **Continuar** | pausada | volta para a fila e segue da última página |
| **Cancelar** | na fila, executando ou pausada | para a execução; em Acrescentar, desfaz o que ela gravou nos endpoints não concluídos |
| **Retomar do checkpoint** | falhou depois das tentativas automáticas | tenta de novo a partir da última página salva |
| **Reprocessar** | terminada, com as páginas ainda guardadas | grava de novo a partir das páginas brutas, **sem chamar a API** |

**Detalhes** mostra o checkpoint de cada endpoint (páginas, registros, gravados, volume, marca d'água) e o log.

> **Reprocessar em Acrescentar** soma as mesmas linhas de novo. Use para recriar uma tabela apagada ou depois de mudar o achatamento (`flatten_level`). Em Substituir, Foto e Atualizar por chave, reprocessar é seguro.

## Aba Execução do conector

| Campo | Padrão | Para quê |
| --- | --- | --- |
| Memória do extrator (MB) | 1024 | limite do extrator; passou, ele é parado e retomado do checkpoint |
| CPU do extrator | 1 | no AKS vira o limite do Job |
| Execuções simultâneas da ferramenta | 2 | vale para todos os conectores do mesmo modelo (ex.: todos os Qualys), para não estourar o limite da API |
| Tentativas automáticas | 3 | quantas vezes tenta de novo sozinho, sempre do checkpoint |
| Tamanho de cada carga (MB) | 1024 | Acrescentar/Atualizar: grava na tabela a cada N MB; Substituir/Foto: uma carga só no fim |
| Dias guardando as páginas brutas | 7 | permite reprocessar sem chamar a API; 0 apaga assim que termina |

A limpeza das páginas vencidas roda de hora em hora. Execuções na fila, rodando ou pausadas nunca têm as páginas apagadas.

## Onde roda

| Ambiente | Como cada execução roda |
| --- | --- |
| VMs (docker compose) | serviço **ingestor**: um processo próprio por execução. `LAKE_INGEST_SLOTS` (padrão 4) diz quantas ao mesmo tempo e `LAKE_INGEST_MEMORY_MB` (padrão 6144) quanta memória somadas. Para mais vazão: `docker compose up -d --scale ingestor=3` |
| AKS | um **Job do Kubernetes por execução**, com a memória e a CPU da aba Execução (`deploy/aks/35-ingestor.yaml`) |

O Dagster continua sendo o relógio: ele põe na fila os conectores cuja agenda venceu, e o ingestor executa. Vários ingestores podem rodar juntos sem pegar a mesma execução.

## Tamanho no storage

Páginas JSON comprimidas costumam ocupar de 10% a 20% do tamanho original: 20 GB de uma API viram de 2 a 4 GB por execução, guardados pelos dias de retenção.
