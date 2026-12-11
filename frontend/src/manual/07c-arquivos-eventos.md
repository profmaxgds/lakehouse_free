# Arquivos e eventos

Em **Ingestão → Arquivos e eventos** ficam duas formas de trazer dados que não vêm de uma API:

- **Pasta de arquivos**: uma pasta que recebe arquivos (exportações JSON, CSV, Parquet, XML) vira uma tabela. Só os arquivos **novos** entram, cada um **uma única vez**. É o equivalente ao *Auto Loader* do Databricks.
- **Fluxo de eventos**: um *Event Hub* do Azure ou um tópico Kafka vira uma tabela atualizada continuamente.

## Pasta de arquivos

1. Crie um **volume** (veja **Volumes, descoberta e linhagem**) ou peça a um administrador um **local externo** apontando para a pasta do storage onde as ferramentas depositam os arquivos.
2. Clique em **Nova pasta de arquivos** e escolha um modelo: JSON, CSV, Parquet ou XML (o modelo XML já vem com `ReportHost` para arquivos `.nessus`).
3. Na aba **Pasta e formato**, informe a **pasta de origem** (ex.: `/Volumes/seguranca/landing/exportacoes/qualys`), o **padrão de nome** (ex.: `*.json`) e a **tabela de destino**.
4. **Testar conexão** lista os arquivos encontrados (nada é gravado).
5. Escolha agenda (cron) ou marque **Modo contínuo**.

### Como funciona

| Etapa | O que a plataforma faz |
| --- | --- |
| Listar | lista a pasta pelo Spark (sem ler o conteúdo) |
| Comparar | consulta o **manifesto** no PostgreSQL: arquivos já ingeridos não entram de novo |
| Lotes | agrupa os novos em lotes (padrão: até 500 arquivos ou 1 GB) |
| Ler | lê o lote; registros com defeito vão inteiros para `_rescued_data`, sem derrubar o lote |
| Gravar | grava no modo escolhido; colunas novas entram sozinhas |
| Marcar | registra cada arquivo como ingerido (ou com falha, com o erro) |

Toda linha recebe `_arquivo_origem` (caminho do arquivo), `_data_arquivo`, `_batch_id`, `_ingested_at` e `_source`.

**Exatamente uma vez**: antes de gravar, o lote é marcado como "processando". Se a execução cair no meio, a próxima apaga as linhas daquele lote (pelo `_batch_id`) e o processa de novo. Um arquivo que falha é tentado de novo nas próximas execuções, até **3 vezes**; depois disso fica parado até alguém clicar em **Tentar de novo** (botão **Arquivos** na lista).

**Tipos**: por padrão os valores de JSON e CSV entram como **texto**, como no Auto Loader. Isso evita que um arquivo com `"cvss": "N/A"` quebre a tabela. Converta os tipos no pipeline (camada silver). Marque **Inferir tipos** se a fonte for confiável.

| Opção | Para que serve |
| --- | --- |
| Incluir subpastas | lê também as subpastas (padrão: sim) |
| Reprocessar arquivos alterados | um arquivo reescrito com o mesmo nome entra de novo (padrão: não; a lista avisa quantos foram ignorados) |
| Opções de leitura (JSON) | repassadas ao Spark: `{"sep": ";", "encoding": "ISO-8859-1"}` no CSV, `{"multiLine": true}` no JSON com um objeto por arquivo |
| Tamanho por lote | aceita unidades: `500mb`, `2gb` |

**Ler tudo de novo** (aba Gravação) zera o manifesto e relê a pasta inteira. Com o modo *acrescentar*, as linhas duplicam: prefira *atualizar por chave* ou *substituir*.

## Fluxo de eventos (Event Hubs e Kafka)

1. Cadastre a credencial: para Event Hubs, tipo **eventhub** com a *connection string* (política com permissão *Listen*); para Kafka, tipo **basic** (usuário e senha SCRAM).
2. Clique em **Novo fluxo de eventos**, escolha **Azure Event Hubs** ou **Kafka** e informe o namespace (`<namespace>.servicebus.windows.net:9093`) e o nome do Event Hub (ou os servidores e o tópico).
3. **Começar de**: *do mais antigo disponível* ou *só o que chegar daqui em diante* (vale só na primeira execução).

Cada execução lê o que chegou desde a última, grava e termina (*Structured Streaming* no modo "disponível agora"). No **modo contínuo**, isso se repete a cada 30 segundos. O progresso fica num *checkpoint* no storage: cada evento entra uma vez, mesmo se a execução cair.

O evento chega como texto em `_raw`, com `chave`, `topico`, `particao`, `posicao` e `evento_em`. Interprete o JSON no pipeline:

```sql
CREATE MATERIALIZED VIEW alertas_defender AS
SELECT j.*, evento_em
FROM (SELECT from_json(_raw, 'id STRING, severity STRING, title STRING, deviceId STRING') AS j, evento_em
      FROM seguranca.bronze_eventos.eventos) x
```

> Defender, Sentinel e as *Diagnostic Settings* do Azure exportam para Event Hubs: é o caminho para trazer eventos quase em tempo real.
