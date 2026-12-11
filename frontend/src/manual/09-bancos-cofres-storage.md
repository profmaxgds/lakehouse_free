# Bancos de dados

A tela **Bancos de dados** cria conectores JDBC para **PostgreSQL, SQL Server, MySQL e Oracle**. A leitura roda no cluster Spark, direto do banco para a tabela Delta, sem passar pela plataforma.

## Criar

1. **Novo banco** → escolha o modelo (ex.: "SQL Server (ex.: banco do SCCM)").
2. Credencial do tipo **password** (usuário e senha do banco), criada em Cofres e credenciais.
3. Aba **Banco e tabelas**: banco, host, porta e database (ou uma **JDBC URL** completa).
4. Para cada tabela:

| Campo | Para que serve | Exemplo |
| --- | --- | --- |
| Tabela de origem | `schema.tabela` no banco | `dbo.v_R_System` |
| Ou consulta SQL | uma consulta no dialeto do banco, em vez da tabela inteira | `SELECT * FROM dbo.v_GS_OS WHERE ...` |
| Tabela de destino | nome no catálogo | `sccm_sistemas` |
| Coluna incremental | coluna de data/ID crescente para trazer só o novo | `LastHWScan` |
| Coluna de partição + faixa | lê em paralelo dividindo a faixa de valores (ex.: ID de 1 a 5.000.000) | `ResourceID`, 1 – 5000000 |
| Chaves p/ atualizar | para o modo atualizar por chave | `ResourceID` |
| Modo de gravação | igual aos conectores de API | Atualizar por chave |

5. **Testar conexão** roda um `SELECT 1` (ou a consulta de teste) e mostra o resultado.

## Desempenho

- Sem coluna de partição, a leitura usa uma conexão só. Com coluna numérica e faixa, o Spark abre várias conexões em paralelo (8 por padrão).
- Use incremental para tabelas grandes que mudam pouco.
- O usuário do banco precisa só de leitura nas tabelas usadas.

> O PostgreSQL entra aqui **apenas como fonte**. Nenhum dado analítico é gravado no PostgreSQL da plataforma.

# Cofres e credenciais

Senhas e chaves das ferramentas ficam **somente no Azure Key Vault**. A plataforma guarda apenas o **nome** do segredo e o lê na hora de usar, sem nunca mostrá-lo de volta.

## Conectar o Azure Key Vault

**Cofres e credenciais → Cofres → Conectar cofre**:

| Campo | O que preencher |
| --- | --- |
| URL do Key Vault | `https://<nome-do-cofre>.vault.azure.net/` |
| Autenticação | **Managed Identity / Workload Identity** (recomendado no AKS: nenhuma chave fica salva) · **Service Principal** (tenant, client id e secret; o secret fica cifrado) · **DefaultAzureCredential** (variáveis de ambiente ou `az login`, útil no Mac) |
| Client ID | da identidade gerenciada (user-assigned) ou do Service Principal |
| Cofre padrão | novas credenciais vão para ele |

Permissão no Azure: dê à identidade a função **Key Vault Secrets User** (só ler) ou **Key Vault Secrets Officer** (ler e gravar, para criar e rotacionar pela tela).

Clique em **Testar conexão**: aparece quantos segredos a identidade enxerga.

O cofre **local (dev)** existe só para testar sem Azure: os segredos ficam cifrados no PostgreSQL com a `LAKE_MASTER_KEY`.

## Criar uma credencial

**Credenciais → Nova credencial**:

1. **Nome** (ex.: `crowdstrike-api`) e **tipo**. O tipo define os campos:

| Tipo | Campos |
| --- | --- |
| `api_key` | API key |
| `basic` / `password` | usuário e senha |
| `bearer` | token |
| `oauth2_client` | client ID e client secret |
| `azure_ad` / `service_principal` | tenant ID, client ID e client secret |
| `jwt_key` | key ID (kid) e chave privada (PEM) ou segredo HMAC |
| `account_key` | account key de storage |

2. **Cofre** e **nome do segredo** no Key Vault (vazio = `lake-<nome>`; só letras, números e hífen).
3. Preencha os campos: o valor vai **direto para o Key Vault** como um JSON.
   Já tem o segredo no Key Vault? Marque **Vincular a um segredo que já existe** e escolha o nome: nada é gravado.
4. **Expira em** (opcional): a lista destaca credenciais vencidas.
5. **Grupos que podem usar** (opcional): limita quem pode escolher a credencial num conector.

## Rotacionar (trocar a senha)

**Editar / rotacionar** → preencha só os campos novos → Salvar. O novo valor vai para o Key Vault e vale **na próxima execução** de todos os conectores que usam a credencial. Trocar o segredo direto no portal do Azure tem o mesmo efeito.

## O que nunca acontece

- A API da plataforma **não devolve** valores de segredos, nem para administradores.
- Os valores **não aparecem** em logs de execução, na auditoria (ficam como `••••`) nem nos notebooks.
- A exportação de configuração leva só os **nomes** dos segredos.

Cada leitura de segredo para teste de conector fica registrada na auditoria.

# Storage

Define **onde** as tabelas Delta são gravadas.

## Cadastrar o ADLS Gen2

**Storage → Novo storage**:

| Campo | Exemplo |
| --- | --- |
| Conta de armazenamento | `stlakehouseprod` (com *hierarchical namespace* ativado) |
| Contêiner | `lake` |
| Caminho base | `prod` (opcional) |
| Autenticação | **Workload Identity do AKS** (recomendado) · Managed Identity · Service Principal (credencial do cofre) · Account key (credencial do cofre) |
| Padrão | novos catálogos usam este storage |

A identidade precisa da função **Storage Blob Data Contributor** no contêiner.

## Acesso dos notebooks aos arquivos (modo governado)

O campo **Acesso dos notebooks aos arquivos** tem duas opções:

| Opção | Como o Spark dos notebooks chega aos arquivos |
| --- | --- |
| Identidade do cluster (padrão) | com a identidade configurada no Spark; a governança vale porque toda leitura passa pelo gateway |
| **Governado** | sem acesso próprio: a cada operação autorizada, a plataforma emite um **SAS de delegação de usuário** só para a pasta da tabela, por 15 minutos (máximo 60), só leitura (`rl`) ou leitura e escrita (`rlwacd`) |

No modo governado:

- o SAS é assinado com a identidade do servidor (sem chave da conta): ela precisa também da função **Storage Blob Delegator** na conta;
- tabelas com **filtro de linha** ou **máscara** nunca recebem SAS: a plataforma calcula o resultado e devolve as linhas;
- cada emissão vai para a auditoria (`credential_vended`: quem, qual tabela, quais permissões, validade);
- o Spark usa o provedor `lake.LakeSasTokenProvider` (já incluído na imagem), que entrega a cada caminho o token certo e **nega** o que não foi autorizado;
- retire do Spark dos notebooks a identidade com acesso ao contêiner (senão ela continua valendo). O Spark dos conectores, pipelines e do Editor SQL continua com a identidade do cluster.

> O modo governado não funciona com *account key*: use Workload Identity, Managed Identity ou Service Principal.

**Testar gravação** grava e lê uma pequena tabela em `_lake_healthcheck/` para confirmar que o Spark consegue acessar.

## Como as pastas ficam organizadas

```
abfss://lake@stlakehouseprod.dfs.core.windows.net/prod/
  _volumes/seguranca/landing/exportacoes/   ← volume (arquivos)
  _checkpoints/connector_12/      ← progresso dos fluxos de eventos
  seguranca/                      ← catálogo
    bronze_crowdstrike/           ← schema
      hosts/                      ← tabela Delta (arquivos parquet + _delta_log)
    gold/
      ativo_360/
```

Um catálogo pode usar um storage diferente (ex.: dados de RH numa conta separada): escolha no cadastro do catálogo.

## E os outros armazenamentos do Azure?

| Serviço | Uso na plataforma |
| --- | --- |
| **ADLS Gen2** | todas as tabelas Delta |
| **Azure Files** | pasta dos notebooks (compartilhada entre JupyterHub e Dagster) |
| **Disk / Elastic SAN** | disco local dos workers Spark e do PostgreSQL |
