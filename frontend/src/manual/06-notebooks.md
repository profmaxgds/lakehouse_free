# Notebooks

A tela **Notebooks** abre o JupyterLab dentro da plataforma. Cada pessoa tem o seu próprio ambiente e a sua pasta de arquivos. O Python já vem conectado ao Spark (via Spark Connect) e à biblioteca `lakehouse_nb`.

No primeiro acesso aparece o notebook **Bem-vindo.ipynb** com exemplos.

## A biblioteca `lakehouse_nb`

```python
from lakehouse_nb import spark, sql, table, write, display, use
```

| Função | O que faz | Exemplo |
| --- | --- | --- |
| `sql(consulta)` | executa SQL **pelo gateway** (com suas permissões). Leituras devolvem um DataFrame Spark | `df = sql("SELECT * FROM seguranca.gold.ativo_360")` |
| `table(nome)` | atalho para `SELECT * FROM nome` | `df = table("seguranca.gold.ativo_360")` |
| `use(nome)` | define o contexto (catálogo ou catálogo.schema) | `use("seguranca.gold")` |
| `display(df, n=100)` | mostra as primeiras linhas como tabela bonita | `display(df)` |
| `write(df, nome, mode, merge_keys)` | grava um DataFrame (Spark ou pandas) numa tabela Delta e registra no catálogo | `write(df, "seguranca.gold.resumo", mode="overwrite")` |
| `spark` | a sessão Spark, para tudo o que o PySpark faz | `spark.range(10).show()` |

Modos do `write`: `"append"` (acrescentar), `"overwrite"` (substituir) e `"merge"` (atualizar por chave, informe `merge_keys=["id"]`).

## SQL direto numa célula

```sql
%%lakesql
SELECT unidade, count(*) AS ativos FROM seguranca.gold.ativo_360 GROUP BY unidade
```

O número depois de `%%lakesql` define quantas linhas mostrar (ex.: `%%lakesql 500`).

## Exemplo completo

```python
from lakehouse_nb import sql, write, display
from pyspark.sql import functions as F

vulns = sql("SELECT * FROM seguranca.gold.vulnerabilidades_abertas")
resumo = (vulns.groupBy("unidade", "severidade")
               .agg(F.count("*").alias("qtd"), F.avg("dias_aberta").alias("idade_media")))
display(resumo)
write(resumo, "seguranca.gold.resumo_vulns_unidade", mode="overwrite")
```

## Segurança nos notebooks

- `sql()`, `table()` e `write()` passam pelo gateway: valem os **mesmos** GRANTs, filtros de linha e máscaras do Editor SQL, e tudo vai para a auditoria.
- Para gravar, o perfil precisa permitir escrita e o grupo precisa de `MODIFY` na tabela (ou `CREATE_TABLE` no schema, para tabelas novas).
- **Use sempre essas funções** para ler e gravar dados do catálogo. Ler arquivos do storage direto pelo `spark` não é o caminho suportado.
- **Storage no modo governado** (Configurações → Storage): o Spark do notebook não tem acesso próprio ao contêiner. A cada `sql()`, `table()` ou `write()` autorizado, a plataforma entrega um **SAS temporário** (15 minutos) só para a pasta daquela tabela, só leitura ou leitura e escrita conforme o seu acesso, e isso fica na auditoria (*credential vending*). Tabelas com filtro de linha ou máscara nunca recebem acesso aos arquivos: a plataforma calcula o resultado e devolve as linhas já filtradas.

## Agendar um notebook

Aba **Agendamentos → Novo agendamento**:

| Campo | Exemplo | Observação |
| --- | --- | --- |
| Nome | Resumo diário | |
| Caminho do notebook | `analises/resumo.ipynb` | relativo à sua pasta |
| Agenda (cron) | `0 6 * * 1-5` | dias úteis às 6h; veja **Agendas (cron)** em Orquestração |
| Parâmetros (JSON) | `{"unidade": "SP"}` | entram na célula marcada com a tag `parameters` |

O orquestrador executa o notebook com o **papermill** e salva uma cópia já executada, com os resultados, em `_execucoes/` na sua pasta. A última execução e o status aparecem na lista.

## O notebook não carrega?

A barra no alto da tela mostra o estado do serviço e do **seu servidor** (pronto, subindo, parado). Se a área ficar em branco ou girando:

| Sintoma | Causa provável | O que fazer |
| --- | --- | --- |
| "Aguardando os notebooks responderem…" logo depois de iniciar | o JupyterHub sobe alguns segundos depois da plataforma | espere: a tela tenta de novo sozinha por 1 minuto e abre quando ele responder |
| "O seu navegador não consegue se conectar a http://localhost:8000" | o serviço jupyterhub parou, ou a porta 8000 não está acessível deste computador | `docker compose ps jupyterhub` (deve estar `Up` com `0.0.0.0:8000->8000/tcp`), `./iniciar.sh logs jupyterhub` e `curl -I http://localhost:8000/hub/health` |
| Fica em branco ao abrir a plataforma por um IP ou nome diferente do configurado | o navegador bloqueia o login entre endereços diferentes | abra a plataforma sempre pelo mesmo endereço (veja **Endereço de acesso**) ou use **Abrir em nova aba** |
| "Subindo" por mais de 2 minutos | o servidor travou ao iniciar | **Reiniciar meu servidor** (os arquivos não se perdem) |
| Serviço "fora do ar" | o contêiner do JupyterHub parou | `./iniciar.sh status` e `./iniciar.sh atualizar` no servidor |
| Depois de atualizar a plataforma | imagem antiga do notebook | `./iniciar.sh atualizar` reconstrói as imagens |

Se em 30 segundos nada carregar, a tela mostra o painel **Não carregou?** com esses passos.

## Dicas

- Seu servidor de notebook desliga sozinho depois de 30 minutos parado (os arquivos ficam). Ao abrir de novo, ele sobe em alguns segundos.
- Para grandes volumes, prefira operações do Spark (`groupBy`, `join`) a converter tudo para pandas (`toPandas()` traz os dados para a memória do seu servidor).
