# Manual da plataforma Lakehouse

> Este arquivo é gerado a partir de `frontend/src/manual/*.md`, o mesmo conteúdo da tela **Ajuda → Manual**.

## Visão geral

A plataforma Lakehouse junta numa só tela tudo o que é preciso para trabalhar com grandes volumes de dados:

- **buscar** dados de APIs (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, CMDB, Elastic, Sentinel, Tenable e mais 20 ferramentas, ou qualquer API REST), de bancos de dados, de pastas de arquivos e de fluxos de eventos;
- **transformar** com pipelines declarativos que validam a qualidade dos dados;
- **guardar** esses dados em tabelas organizadas e versionadas no Azure Data Lake;
- **analisar** com SQL ou com notebooks Python (PySpark);
- **publicar** indicadores em painéis, alertas e no Power BI;
- **controlar** quem vê o quê e **registrar** tudo o que acontece.

### Como as peças se encaixam

| Peça | Para que serve | Onde fica |
| --- | --- | --- |
| **Plataforma: telas** (esta tela) | as páginas que você usa; o mesmo endereço também encaminha as chamadas para a API | contêiner `frontend` (pasta `frontend/`) |
| **Plataforma: API** | regras de acesso, catálogo, gateway SQL, conectores, configurações | contêiner `api` (pasta `backend/api/`) |
| **PostgreSQL** | guarda os dados *da aplicação*: usuários, logins, permissões, catálogo, conectores, painéis, auditoria | contêiner `postgres` ou Azure Database for PostgreSQL |
| **Spark** | o motor que lê, transforma e grava grandes volumes de dados | contêineres `spark-*` ou pods no AKS |
| **Delta Lake no ADLS** | onde ficam as tabelas de dados de verdade | conta de armazenamento do Azure |
| **Azure Key Vault** | onde ficam as senhas e chaves das APIs | Azure |
| **Dagster** | o "relógio": dispara conectores, notebooks, alertas e manutenção nos horários definidos | contêineres `dagster-*` |
| **JupyterHub** | os notebooks de cada usuário | contêiner `jupyterhub` |

> **Regra de ouro:** dados analíticos (inventários, vulnerabilidades, logs) ficam **só** nas tabelas Delta. O PostgreSQL guarda apenas o que a aplicação precisa para funcionar.

### Conceitos que aparecem em todo o manual

#### Catálogo, schema e tabela

Os dados são organizados em três níveis, como pastas dentro de pastas:

```
catálogo  →  schema  →  tabela
seguranca →  gold    →  ativo_360        (nome completo: seguranca.gold.ativo_360)
```

- **Catálogo**: um grande assunto ou área (ex.: `seguranca`, `infra`, `financeiro`).
- **Schema**: um agrupamento dentro do catálogo. Costuma separar a origem ou a camada (ex.: `bronze_tanium`, `silver`, `gold`).
- **Tabela**: os dados propriamente ditos. Pode ser também uma **view**, que é uma consulta salva que se comporta como tabela.

#### Camadas bronze, silver e gold (arquitetura medalhão)

| Camada | O que tem | Quem usa |
| --- | --- | --- |
| **Bronze** | o dado como veio da API, sem tratamento, mais o JSON original | engenheiros de dados |
| **Silver** | dado limpo, com nomes padronizados, sem duplicidades, cruzando fontes | engenheiros e analistas |
| **Gold** | tabelas prontas para responder perguntas de negócio (indicadores, filas, rankings) | analistas, painéis, Power BI |

O caminho normal é: **conector → bronze → (SQL ou notebook) → silver → gold → painéis e Power BI**.

#### Delta Lake

Todas as tabelas são do formato **Delta**. Na prática isso traz três vantagens:

1. **Histórico de versões**: cada gravação vira uma versão. Dá para ver o que mudou (`DESCRIBE HISTORY`) e voltar atrás (`RESTORE`).
2. **Atualização por chave**: dá para atualizar registros que já existem sem duplicar (comando `MERGE`).
3. **Evolução de esquema**: se a API passar a mandar uma coluna nova, ela entra na tabela sozinha.

#### Perfil, grupo e privilégio

São três ideias diferentes que trabalham juntas:

- **Perfil** diz **o que a pessoa pode fazer** na plataforma (ex.: analista só lê; engenheiro também grava e cria conectores).
- **Grupo** junta pessoas (ex.: `soc_sp`, `gestores`).
- **Privilégio** diz **sobre quais dados** um grupo pode agir (ex.: o grupo `soc_sp` pode ler o schema `seguranca.gold`).

Permissões são sempre dadas a **grupos**, nunca a pessoas. Para dar acesso a alguém, coloque a pessoa no grupo certo.

### Mapa das telas

| Menu | Para que serve | Seção do manual |
| --- | --- | --- |
| Visão geral | números do dia e últimas execuções | — |
| Catálogo | navegar pelas tabelas, buscar dados, ver colunas, amostra, histórico, linhagem, impacto, acessos | Catálogo; Volumes, descoberta e linhagem |
| Volumes | pastas de arquivos governadas e locais externos | Volumes, descoberta e linhagem |
| Editor SQL | consultar e transformar dados com SQL | Editor SQL |
| Notebooks | análises em Python/PySpark | Notebooks |
| Painéis | indicadores, gráficos, métricas e alertas | Painéis, métricas e alertas |
| Conectores de API | buscar dados de APIs | Conectores de API |
| Bancos de dados | buscar dados de PostgreSQL, SQL Server, MySQL, Oracle | Bancos de dados |
| Arquivos e eventos | ingestão contínua de pastas (só arquivos novos) e de Event Hubs/Kafka | Arquivos e eventos |
| Pipelines | bronze → silver → gold declarativo, com expectativas de qualidade | Pipelines declarativos |
| Cofres e credenciais | senhas e chaves das APIs (Azure Key Vault) | Cofres e credenciais |
| Storage | onde as tabelas são gravadas (ADLS) e o modo de acesso dos notebooks | Storage |
| Desempenho | acelerador nativo, comparativo de consultas, manutenção | Desempenho |
| Acessos | usuários, grupos, máscaras, pedidos de acesso | Acessos e permissões |
| Auditoria | quem fez o quê e quando | Auditoria |
| Configurações | conta, aparência (temas), Power BI, segurança, endereço de acesso, SSO, notificações, dados de exemplo | Configurações |
| Manual | este documento | — |

O menu mostra só o que o seu perfil permite. Se você não vê uma tela, peça ao administrador.

**Menu recolhido:** o botão ao lado do nome da plataforma (ou **Ctrl+B**, **Cmd+B** no Mac) recolhe o menu e deixa só os ícones, liberando espaço para o editor SQL e os painéis. Passe o mouse sobre um ícone para ver o nome da tela. A escolha fica salva para você.

## Primeiros passos

### Entrar pela primeira vez

1. Abra a plataforma no navegador (no computador local: `http://localhost:8080`).
2. Entre com o administrador criado na instalação: usuário **admin**, senha **Admin@12345** (ou a definida no arquivo `.env`).
3. Vá em **Configurações → Minha conta** e **troque a senha**.
4. Ainda em Minha conta, ative o **MFA** (autenticação em dois fatores).

### Quer só conhecer a plataforma? Gere os dados de exemplo

Em **Configurações → Dados de exemplo**, clique em **Gerar dados de exemplo**. Em menos de um minuto você terá uma empresa fictícia completa:
conectores, tabelas bronze, silver e gold, painéis, usuários com permissões diferentes e conjuntos para o Power BI.
Veja a seção **Dados de exemplo** para saber o que é criado e como os indicadores são calculados.

### Roteiro do administrador para um ambiente real

Siga nesta ordem. Cada passo tem uma seção própria no manual.

| # | Onde | O que fazer |
| --- | --- | --- |
| 1 | Storage | Cadastrar a conta do ADLS Gen2 e clicar em **Testar gravação**. |
| 2 | Cofres e credenciais → Cofres | Conectar o Azure Key Vault e clicar em **Testar conexão**. |
| 3 | Cofres e credenciais → Credenciais | Criar uma credencial para cada ferramenta (Tanium, Qualys, CrowdStrike…). |
| 4 | Acessos → Grupos | Criar os grupos (ex.: `engenharia_dados`, `soc_sp`, `gestores`). |
| 5 | Acessos → Usuários | Criar os usuários, escolher o perfil, os grupos e os atributos (ex.: unidade). |
| 6 | Catálogo | Criar o catálogo (ex.: `seguranca`) com o grupo dono. |
| 7 | Conectores de API | Criar um conector a partir do modelo, **Testar conexão**, definir destino e agenda, salvar e **Executar**. |
| 8 | Editor SQL ou Notebooks | Montar as tabelas silver e gold a partir do bronze. |
| 9 | Catálogo → Acessos | Conceder leitura das tabelas gold aos grupos de analistas. |
| 10 | Painéis | Criar métricas e painéis; compartilhar com os grupos. |
| 11 | Configurações → Power BI | Publicar conjuntos de dados para quem usa Power BI. |
| 12 | Configurações → Login (SSO) | (Opcional) Ligar o login com a conta Microsoft da empresa. |

### Atalhos úteis

| Atalho | Onde | O que faz |
| --- | --- | --- |
| **Ctrl + Enter** (Windows) / **⌘ + Enter** (Mac) | Editor SQL, editores de widget | executa o SQL (ou só o trecho selecionado) |
| **Esc** | qualquer janela | fecha a janela |
| **Ctrl + Espaço** | editores de SQL | mostra sugestões de tabelas e colunas |

## Login, senha, MFA e tokens

### Formas de entrar

| Forma | Como funciona | Quando usar |
| --- | --- | --- |
| **Usuário local** | usuário e senha cadastrados na plataforma | administração, ambientes sem SSO |
| **SSO Microsoft (Entra ID)** | botão "Entrar com Microsoft" na tela de login | uso diário na empresa: usa a mesma conta e o MFA corporativos |
| **Token de acesso pessoal** | uma chave longa começando com `lkp_` | Power BI, Excel, scripts e integrações |

### Regras de segurança do login

Todos os valores abaixo são ajustáveis em **Configurações → Segurança**.

| Regra | Padrão | O que acontece |
| --- | --- | --- |
| Senha forte | 12 caracteres, maiúscula, minúscula, número e símbolo | senhas muito comuns ou com o nome de usuário são recusadas |
| Bloqueio da conta | 5 senhas erradas | a conta fica bloqueada por 15 minutos; um administrador pode desbloquear em Acessos → Usuários |
| Limite por endereço | 30 tentativas erradas em 10 minutos | o endereço IP espera alguns minutos antes de tentar de novo, mesmo trocando de usuário |
| Inatividade | 30 minutos sem uso | a sessão é encerrada e a tela de login volta com o aviso "Sessão encerrada por inatividade" |
| Duração máxima | 12 horas | mesmo em uso, depois desse tempo é preciso entrar de novo |
| Senha do administrador | troca obrigatória | quem recebe uma senha criada ou redefinida por um administrador escolhe uma nova no primeiro acesso |
| Validade da senha | não vence | se o administrador definir dias, a troca é pedida quando a senha vencer |
| MFA obrigatório | desligado | ligado, quem ainda não tem MFA cadastra antes de usar a plataforma |

Enquanto a troca de senha ou o cadastro do MFA estão pendentes, a sessão só serve para isso: as outras telas e a API ficam bloqueadas.

Todo login, logout, falha, bloqueio e troca de senha fica na **Auditoria**.

### Trocar a senha

**Configurações → Minha conta → Senha**: informe a senha atual e a nova. A troca **encerra as sessões abertas em outros navegadores**; a sua continua. Quem entra por SSO troca a senha no próprio Microsoft.

### Sair de todos os dispositivos

Esqueceu a plataforma aberta em outro computador? **Configurações → Minha conta → Sair de todos os dispositivos** encerra todas as suas sessões, inclusive a atual. O botão **Sair** do menu encerra só a sessão deste navegador, e ela deixa de valer na hora (não fica esperando expirar).

### Ativar o MFA (autenticação em dois fatores)

1. **Configurações → Minha conta → Configurar MFA**.
2. Abra o Microsoft Authenticator, Google Authenticator ou similar e adicione uma conta pela **chave** mostrada (ou pelo link `otpauth://`).
3. Digite o código de 6 dígitos que o aplicativo mostrar e clique em **Ativar**.
4. A partir daí, o login pede o código depois da senha.

Perdeu o celular ou trocou de aparelho? Um administrador clica em **Reiniciar MFA** no seu usuário (Acessos → Usuários) e você cadastra de novo. Por segurança, você não consegue trocar o MFA sozinho depois de ativado: assim, quem roubar uma sessão aberta não consegue trocar o seu segundo fator.

### Tokens de acesso pessoal

O token é uma "senha de aplicativo": serve para ferramentas que não fazem o login pela tela (Power BI, Excel, scripts).

- Crie em **Configurações → Minha conta → Gerar token** (validade de 90 dias) ou em **Configurações → Power BI → Gerar token** (180 dias). Todo token vence em no máximo 1 ano.
- O token **aparece uma única vez**. Copie e guarde num lugar seguro.
- O token tem **as mesmas permissões que você**. Se você perder um acesso, o token perde junto.
- Para cortar o acesso, clique em **Revogar**. Sua senha continua a mesma.
- Em scripts, envie no cabeçalho: `Authorization: Bearer lkp_...`.

> Nunca use sua senha em ferramentas externas. Use sempre um token: dá para revogar a qualquer momento sem trocar a senha.


### Aparência: temas e menu

Em **Configurações → Aparência** cada pessoa escolhe o seu tema. A escolha vale em qualquer computador e muda também o editor SQL, os gráficos dos painéis e a tela de login deste navegador.

| Grupo | Temas |
| --- | --- |
| Plataforma | **Azul claro** (padrão, igual ao Painel de Vulnerabilidades), **Azul com menu escuro**, **Azul escuro**, **Verde** (versão anterior) |
| Populares entre programadores | **Dracula**, **Monokai**, **One Dark**, **Nord**, **Solarized escuro**, **Solarized claro**, **GitHub escuro** |
| Acessibilidade | **Alto contraste** |
| Automático | segue o claro/escuro do sistema operacional e troca sozinho quando o sistema troca |

O administrador define, na mesma tela, o **tema padrão** (de quem ainda não escolheu, inclusive na tela de login) e o **nome** exibido no menu e no login.

Os notebooks (JupyterLab) têm tema próprio: dentro do notebook, **Settings → Theme**.

## Catálogo

O Catálogo é o "explorador de arquivos" dos dados. À esquerda fica a árvore **catálogo → schema → tabela**; à direita, os detalhes do que estiver selecionado.

Você só enxerga na árvore o que tem permissão de usar. Se uma tabela não aparece, provavelmente falta acesso (veja **Pedir acesso** abaixo).

### Buscar uma tabela

Digite parte do nome na caixa **Buscar tabela…** no topo da árvore. A árvore se abre mostrando só o que combina.

### Criar catálogo e schema

- **Novo catálogo** (só administradores): informe nome, descrição, **grupo dono** e, se quiser, um storage diferente do padrão.
- **Novo schema** (engenheiros e donos): escolha o catálogo e dê um nome.

Regras para nomes: letras minúsculas, números e `_`, começando por letra. Exemplos: `seguranca`, `bronze_tanium`, `gold`.

> O **grupo dono** de um catálogo tem todos os privilégios nele e em tudo o que está dentro, e pode conceder acesso aos outros grupos.

Também dá para criar pelo Editor SQL: `CREATE CATALOG seguranca` e `CREATE SCHEMA seguranca.gold`.

Tabelas normalmente **não são criadas aqui**: elas nascem quando um conector grava pela primeira vez, ou com `CREATE TABLE ... AS SELECT` no Editor SQL ou com `write()` nos notebooks.

### Detalhes de uma tabela

Ao clicar numa tabela, aparecem a descrição, quem criou, quando foi atualizada e de qual conector veio. As abas:

| Aba | O que mostra |
| --- | --- |
| **Colunas** | nome, tipo, descrição e tags de cada coluna |
| **Amostra** | as primeiras 100 linhas (já com os filtros e máscaras que valem para você) |
| **Histórico** | as versões Delta: quando, qual operação, quantas linhas |
| **Acessos** | quem tem acesso e com qual privilégio (para quem gerencia a tabela); para os demais, o formulário de **Pedir acesso** |
| **Filtros de linha** | as regras que limitam quais linhas cada grupo vê |

Botões no topo:

- **Consultar no SQL**: abre o Editor SQL já com um `SELECT` da tabela.
- **Atualizar esquema**: relê as colunas da tabela no storage (use se a tabela foi alterada por fora).
- **Editar metadados**: muda descrição, descrição de cada coluna e **tags** (só donos ou quem tem `MANAGE`).
- **Remover**: tira a tabela do catálogo. **Os dados não são apagados** do storage: dá para recuperar.

### Tags de coluna e máscaras

Tags são etiquetas nas colunas. Duas já vêm configuradas como máscaras:

| Tag | Efeito para quem não está isento |
| --- | --- |
| `pii` | o valor aparece como `***` |
| `confidencial` | o valor aparece como um código (hash SHA-256): dá para contar e cruzar, mas não para ler |

Exemplo: marque a coluna `responsavel_email` com `pii`. A partir daí, analistas veem `***` no Editor SQL, nos notebooks, nos painéis e no Power BI. Quem está num grupo isento (e os administradores) vê o valor real.
Para criar outras máscaras, veja **Acessos → Máscaras de coluna**.

### Histórico e voltar uma versão

A aba **Histórico** lista as versões. Para voltar a tabela a uma versão anterior (por exemplo, depois de uma carga errada), use no Editor SQL:

```sql
DESCRIBE HISTORY seguranca.bronze_crowdstrike.hosts;          -- veja o número da versão boa
RESTORE TABLE seguranca.bronze_crowdstrike.hosts TO VERSION AS OF 12;
```

`RESTORE` exige o privilégio `MANAGE` na tabela.

### Pedir acesso

Se você vê a tabela mas não consegue ler as linhas, ou precisa gravar nela:

1. Abra a tabela e vá na aba **Acessos**.
2. Escolha um dos **seus grupos**, o privilégio (`SELECT` para ler, `MODIFY` para gravar) e escreva uma justificativa.
3. Clique em **Pedir acesso**. O dono do catálogo vê o pedido em **Acessos → Pedidos de acesso** e aprova ou nega.

Ao aprovar, a plataforma já concede também o `USE_CATALOG` e o `USE_SCHEMA` necessários.

## Volumes, descoberta e linhagem

O catálogo governa mais do que tabelas: arquivos (volumes e locais externos), a busca por dados e o caminho que cada coluna percorreu (linhagem). É o equivalente ao *Unity Catalog* do Databricks.

### Volumes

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

### Locais externos

Um **local externo** aponta para uma pasta que já existe no storage (ex.: onde um sistema deposita arquivos): `abfss://contêiner@conta.dfs.core.windows.net/pasta`. Só administradores criam; o acesso é **somente leitura** pela plataforma.

```sql
CREATE EXTERNAL LOCATION exportacoes_qualys URL 'abfss://landing@contalake.dfs.core.windows.net/qualys'
GRANT READ_FILES ON EXTERNAL LOCATION exportacoes_qualys TO `time-vulnerabilidades`
SHOW EXTERNAL LOCATIONS
```

A plataforma lê com a identidade do servidor: ninguém recebe a chave do storage.

### Descobrir dados

O botão **Descobrir dados** no catálogo abre a busca. Ela procura no **nome**, na **descrição**, nas **tags** e nos **nomes e descrições das colunas** (ex.: buscar `cvss` acha toda tabela com uma coluna de CVSS). Os resultados vêm ordenados por relevância e por **uso**: quantas consultas citaram a tabela nos últimos 30 dias. Só aparecem tabelas que você pode ler.

**Selos**: o dono da tabela marca em **Selo e clusterização**:

| Selo | Significado |
| --- | --- |
| ✔ certificada | fonte oficial; sobe no ranking da busca |
| ⚠ obsoleta | não use em coisas novas; desce no ranking |

### Linhagem

A aba **Linhagem** de uma tabela mostra de onde ela vem (à esquerda) e para onde vai (à direita), até 6 níveis. A plataforma registra a linhagem sozinha quando a tabela é criada ou atualizada por:

- SQL (`CREATE TABLE … AS SELECT`, `INSERT … SELECT`, `MERGE`, `CREATE VIEW`);
- pipelines (inclusive através das views temporárias);
- conectores (a origem aparece como `api:conector/endpoint`, `files:pasta` ou `events:tópico`).

A linhagem é **por coluna**: escolha uma coluna para ver exatamente de qual coluna de origem ela vem, mesmo através de CTEs e subconsultas. Tabelas que você não pode ler aparecem como **restrita**, sem o nome.

### Impacto

A aba **Impacto** responde "o que quebra se eu mudar ou apagar esta tabela (ou esta coluna)?": tabelas derivadas (em cascata), painéis, métricas, conjuntos do Power BI, consultas salvas e pipelines que a usam. Consulte antes de renomear ou remover colunas.

### Tabelas de sistema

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

## Editor SQL

O Editor SQL roda **Spark SQL** sobre as tabelas Delta. Toda consulta passa pelo **gateway** da plataforma, que confere suas permissões, aplica filtros de linha e máscaras e registra tudo na auditoria.

### A tela

- **À esquerda**: consultas **Salvas** (suas e as compartilhadas com seus grupos) e o **Histórico** das suas últimas execuções. Clique para carregar no editor.
- **Em cima**: as **abas de consulta**. Cada aba tem seu próprio texto e seu próprio resultado, e todas ficam guardadas no navegador (continuam lá ao voltar).
- **No centro**: o editor, com destaque de sintaxe e sugestões de tabelas e colunas (comece a digitar ou use Ctrl + Espaço; depois de `catalogo.` aparecem os schemas, depois as tabelas, depois as colunas).
- **Embaixo**: o resultado, com número de linhas, tempo e as tabelas usadas.

### Abas de consulta

- **+ Nova consulta** (no topo) ou o **+** no fim das abas abre uma aba em branco. Atalho: **Ctrl/⌘ + Alt + N**.
- **Duplo clique** no nome renomeia; o **×** fecha (se for a última, fica uma aba vazia).
- Clicar numa consulta **salva** (★) ou num item do **histórico** abre numa aba nova, sem apagar o que você estava escrevendo.
- **Salvar** grava a aba como consulta salva; em consultas compartilhadas por outra pessoa, **Salvar como…** cria uma cópia sua. Passe o mouse numa consulta salva sua para ver o **✕** de apagar.

### Executar

- **▶ Executar** ou **Ctrl/⌘ + Enter** roda o conteúdo do editor.
- Se houver um **trecho selecionado**, roda só o trecho. Útil para guardar vários comandos no editor e rodar um de cada vez.
- **Um comando por vez**: `;` separando dois comandos não é aceito (dentro de textos entre aspas, pode).
- O resultado mostra até **5.000 linhas** (ajustável em Configurações → Cluster). Para mais, use **Exportar CSV** ou um conjunto do Power BI.

### Contexto (USE)

Em vez de escrever o nome completo sempre, defina o contexto:

```sql
USE seguranca.gold;
SELECT * FROM ativo_360 LIMIT 10;     -- vale seguranca.gold.ativo_360
```

O contexto atual aparece na barra do editor. Nomes com duas partes (`gold.ativo_360`) usam o catálogo do contexto.

### Ver o resultado como gráfico

Clique em **Gráfico** e escolha o tipo (barras, barras horizontais, linha, área, empilhado, rosca). A **primeira coluna** vira o eixo (categorias) e as **demais**, as séries. Para fixar um gráfico, crie um widget num painel.

### Salvar e compartilhar

**Salvar** pede nome, pasta e, se quiser, grupos com quem compartilhar. Quem está nesses grupos vê a consulta em **Salvas** (e só consegue executar o que as permissões dele permitem).

### Exportar

**Exportar CSV** baixa o resultado completo, separado por `;` e com acentos corretos para abrir no Excel. Toda exportação fica registrada na auditoria.

### Comandos da plataforma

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

### Exemplos práticos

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

### O que o editor bloqueia (e por quê)

| Situação | Mensagem | O que fazer |
| --- | --- | --- |
| Sem permissão na tabela | "sem permissão SELECT em …" | peça acesso pela aba Acessos da tabela |
| Perfil sem escrita | "seu perfil (analyst) não permite…" | peça ao administrador outro perfil |
| Ler caminho direto do storage (``delta.`abfss://…` ``) | "acesso direto a arquivos… não é permitido" | use o nome do catálogo |
| Dois comandos juntos | "execute um comando por vez" | rode um de cada vez |

## Notebooks

A tela **Notebooks** abre o JupyterLab dentro da plataforma. Cada pessoa tem o seu próprio ambiente e a sua pasta de arquivos. O Python já vem conectado ao Spark (via Spark Connect) e à biblioteca `lakehouse_nb`.

No primeiro acesso aparece o notebook **Bem-vindo.ipynb** com exemplos.

### A biblioteca `lakehouse_nb`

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

### SQL direto numa célula

```sql
%%lakesql
SELECT unidade, count(*) AS ativos FROM seguranca.gold.ativo_360 GROUP BY unidade
```

O número depois de `%%lakesql` define quantas linhas mostrar (ex.: `%%lakesql 500`).

### Exemplo completo

```python
from lakehouse_nb import sql, write, display
from pyspark.sql import functions as F

vulns = sql("SELECT * FROM seguranca.gold.vulnerabilidades_abertas")
resumo = (vulns.groupBy("unidade", "severidade")
               .agg(F.count("*").alias("qtd"), F.avg("dias_aberta").alias("idade_media")))
display(resumo)
write(resumo, "seguranca.gold.resumo_vulns_unidade", mode="overwrite")
```

### Segurança nos notebooks

- `sql()`, `table()` e `write()` passam pelo gateway: valem os **mesmos** GRANTs, filtros de linha e máscaras do Editor SQL, e tudo vai para a auditoria.
- Para gravar, o perfil precisa permitir escrita e o grupo precisa de `MODIFY` na tabela (ou `CREATE_TABLE` no schema, para tabelas novas).
- **Use sempre essas funções** para ler e gravar dados do catálogo. Ler arquivos do storage direto pelo `spark` não é o caminho suportado.
- **Storage no modo governado** (Configurações → Storage): o Spark do notebook não tem acesso próprio ao contêiner. A cada `sql()`, `table()` ou `write()` autorizado, a plataforma entrega um **SAS temporário** (15 minutos) só para a pasta daquela tabela, só leitura ou leitura e escrita conforme o seu acesso, e isso fica na auditoria (*credential vending*). Tabelas com filtro de linha ou máscara nunca recebem acesso aos arquivos: a plataforma calcula o resultado e devolve as linhas já filtradas.

### Agendar um notebook

Aba **Agendamentos → Novo agendamento**:

| Campo | Exemplo | Observação |
| --- | --- | --- |
| Nome | Resumo diário | |
| Caminho do notebook | `analises/resumo.ipynb` | relativo à sua pasta |
| Agenda (cron) | `0 6 * * 1-5` | dias úteis às 6h; veja **Agendas (cron)** em Orquestração |
| Parâmetros (JSON) | `{"unidade": "SP"}` | entram na célula marcada com a tag `parameters` |

O orquestrador executa o notebook com o **papermill** e salva uma cópia já executada, com os resultados, em `_execucoes/` na sua pasta. A última execução e o status aparecem na lista.

### O notebook não carrega?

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

### Dicas

- Seu servidor de notebook desliga sozinho depois de 30 minutos parado (os arquivos ficam). Ao abrir de novo, ele sobe em alguns segundos.
- Para grandes volumes, prefira operações do Spark (`groupBy`, `join`) a converter tudo para pandas (`toPandas()` traz os dados para a memória do seu servidor).

## Conectores de API

Um conector busca dados de uma API e grava em tabelas do catálogo. Cada **endpoint** do conector (ex.: hosts, vulnerabilidades) vira **uma tabela**.

### Criar um conector em 6 passos

1. **Conectores de API → Novo conector**.
2. Aba **Geral e destino**:
   - **Modelo**: escolha a ferramenta (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, ServiceNow, Red Hat Insights, BigFix ou "API REST genérica"). O modelo preenche autenticação, endpoints, paginação, incremental e modo de gravação.
   - **Nome** e **descrição**.
   - **Credencial do cofre**: a credencial com a chave ou senha da API (crie antes em Cofres e credenciais). O modelo indica o tipo esperado.
   - **Destino**: catálogo, schema (criado sozinho se não existir) e um prefixo opcional para as tabelas.
   - **Modo de gravação padrão**, **agenda** e **ativo**.
3. Aba **API e endpoints**: troque a **URL base** pela do seu tenant (ex.: `https://SUA-INSTANCIA.service-now.com`) e revise os endpoints.
4. Clique em **Testar conexão**: a plataforma chama a API e mostra até 10 registros de amostra. **Nada é gravado no teste.**
5. **Salvar**. Cada salvamento cria uma nova **versão** do conector.
6. **Executar** na lista, ou espere a agenda.

### Modelos prontos

| Modelo | Autenticação | Endpoints → tabelas | Gravação recomendada |
| --- | --- | --- | --- |
| Tanium (Gateway GraphQL) | token no header `session` | endpoints | atualizar por `node_id` |
| Qualys VMDR | Básica (usuário e senha) + header `X-Requested-With` | hosts, detections, knowledge_base | hosts e detections: atualizar por `id`; knowledge base: substituir |
| CrowdStrike Falcon | OAuth2 client credentials | hosts (em duas etapas), vulnerabilities (Spotlight) | hosts: atualizar por `device_id`; vulnerabilidades: foto diária |
| Microsoft Defender for Endpoint | Entra ID (tenant, client id, secret) | machines, machine_vulnerabilities, software | machines: atualizar por `id`; vulnerabilidades: foto diária; software: substituir |
| Trend Micro Vision One | Bearer token | endpoints | atualizar por `agentguid` |
| ServiceNow CMDB | Básica | cmdb_ci_computer, cmdb_ci_server | atualizar por `sys_id` (incremental por `sys_updated_on`) |
| Red Hat Insights | OAuth2 client credentials | hosts | atualizar por `id` |
| HCL BigFix | Básica (XML, consulta "relevance") | computers | foto diária |
| API REST genérica | API key | um exemplo para adaptar | acrescentar |

São **30 modelos em 10 categorias**. No campo **Modelo** eles aparecem agrupados por categoria e, ao escolher um, a caixa **Padrão da API** resume as regras daquela ferramenta (autenticação, paginação, limites). Os de segurança estão no capítulo **Integrações de segurança e padrões de cada ferramenta**.

> Os modelos seguem a documentação pública de cada fornecedor. Versões de API mudam: sempre **teste** antes de ativar e ajuste caminhos e campos se precisar.

### Autenticação

Os campos **não secretos** (URLs, nome do header, escopo) ficam no conector. Os **secretos** (chave, senha, client secret, chave privada) ficam só na **credencial do cofre** e são lidos na hora da execução.

| Tipo | Campos no conector | Campos na credencial | Como é enviado |
| --- | --- | --- | --- |
| Sem autenticação | — | — | — |
| API key | nome do header (ex.: `X-Api-Key`, `session`), prefixo (ex.: `Bearer `), onde enviar (header ou query) | `api_key` | header ou parâmetro com a chave |
| Básica | — | `username`, `password` | `Authorization: Basic …` |
| Bearer token fixo | — | `token` | `Authorization: Bearer …` |
| OAuth2 client credentials | URL do token, escopo, audience, envio do client (corpo ou básica) | `client_id`, `client_secret` | pede um token e o renova sozinho antes de vencer |
| Microsoft Entra ID | tenant (ou na credencial), escopo | `tenant_id`, `client_id`, `client_secret` | token do Entra ID (Defender, Graph) |
| JWT assinado | algoritmo (RS256/HS256), iss, sub, aud, validade, URL de troca (opcional) | `private_key` (RS256) ou `secret` (HS256), `key_id` opcional | assina um JWT a cada chamada, ou troca o JWT por um token |
| Login de sessão | URL de login, caminho do token na resposta, header da sessão | `username`, `password` ou `api_key` | faz login, guarda o token de sessão e renova |
| Cabeçalhos com segredos | um JSON de cabeçalhos com `{campo}` (ex.: `{"X-ApiKeys": "accessKey={access_key}; secretKey={secret_key}"}`) | os campos usados no modelo | monta os cabeçalhos a cada chamada (Tenable, Wiz, Proofpoint) |
| Cortex XDR (avançada) | — | `key_id`, `api_key` | nonce + horário + hash SHA-256 a cada chamada |
| Cisco Duo (HMAC) | — | `integration_key`, `secret_key` | assina cada requisição (HMAC-SHA512 sobre data, método, host, caminho e parâmetros) |
| AWS Signature V4 | região e serviço (ex.: `us-east-1`, `securityhub`) | `access_key_id`, `secret_access_key`, `session_token` (opcional) | assina cada requisição como o SDK da AWS |

Se a API responder **401**, o conector renova o token e tenta de novo uma vez.

### Endpoints

Cada endpoint tem:

| Campo | Para que serve | Exemplo |
| --- | --- | --- |
| Nome | identifica o endpoint e a marca d'água | `hosts` |
| Método | GET ou POST | `GET` |
| Caminho | parte da URL depois da URL base | `/api/now/table/cmdb_ci_computer` |
| Tabela de destino | nome da tabela (vazio = nome do endpoint) | `cmdb_ci_computer` |
| Caminho dos registros | onde está a lista de registros na resposta | `result`, `data`, `value`, `resources` |
| Formato | JSON ou XML (Qualys e BigFix usam XML) | `xml` |
| Paginação | como pedir as próximas páginas (veja abaixo) | Offset + limit |
| Modo de gravação | como gravar (veja **Modos de gravação**) | Atualizar por chave |
| Chaves para atualizar | colunas que identificam o registro (no modo atualizar) | `sys_id` |
| Incremental | campo de data e parâmetro da API para trazer só o que mudou | `sys_updated_on` |
| Parâmetros de consulta | parâmetros fixos da URL (JSON) | `{"sysparm_limit": 1000}` |

O **caminho** usa pontos para entrar em objetos: `data.endpoints.edges` significa "dentro de data, dentro de endpoints, a lista edges". Chaves que já têm ponto, como `@odata.nextLink`, também funcionam.

### Paginação

| Tipo | Como funciona | Campos | Exemplo de API |
| --- | --- | --- | --- |
| Sem paginação | uma chamada só | — | knowledge base |
| Offset + limit | pede `offset=0,100,200…` até vir menos que o tamanho da página | parâmetro de offset, de limit, tamanho | ServiceNow (`sysparm_offset`) |
| Número da página | pede `page=1,2,3…` | parâmetro da página, do tamanho, tamanho, primeira página | Red Hat Insights |
| Cursor | a resposta traz um token para a próxima página | parâmetro do cursor, caminho do próximo cursor, "cursor no corpo" para GraphQL | CrowdStrike, Tanium |
| Próxima URL | a resposta traz a URL completa da próxima página | caminho da próxima URL | Defender (`@odata.nextLink`), Qualys (`WARNING.URL`) |
| Header Link | a próxima página vem no cabeçalho `Link: <…>; rel="next"` | — | GitHub e similares |
| search_after (Elastic) | ordena por campos fixos e manda os valores do último registro; abre um **PIT** (ponto no tempo) para a leitura ser consistente e o fecha no fim | `sort`, `pit_keep_alive` | Elastic Security / Elasticsearch |
| Janela de tempo | divide o período em janelas (ex.: 120 dias no NVD) e pagina dentro de cada uma; a marca d'água vira o fim da última janela | `window`, `start_param`, `end_param`, `format` | NVD, Okta System Log |
| Exportação assíncrona | pede a exportação, consulta o status até ficar pronta e baixa os pedaços | `request`, `status`, `chunk` | Tenable VM, Rapid7 |

O **offset** também aceita `end_param` (APIs que pedem início e fim, como o Cortex XDR `search_from`/`search_to`), e cursores que chegam como lista são unidos. Respostas em colunas (`columns_path` + `rows_path`, como o Sentinel e o Azure Resource Graph) viram linhas normais; `unwrap` tira um envelope; a **descoberta** faz uma primeira chamada para achar a URL regional e cabeçalhos (Sophos Central).

### Incremental (marca d'água)

Para não baixar tudo a cada execução:

- **Campo**: o campo do registro que indica a última alteração (ex.: `modified_timestamp`). O maior valor recebido vira a **marca d'água**.
- **Parâmetro**: o parâmetro da API que filtra por data (ex.: `filter`, `sysparm_query`).
- **Modelo do valor**: como montar o filtro, com `{watermark}` no lugar da data. Ex.: `modified_timestamp:>'{watermark}'`.
- **Valor inicial**: de onde começar na primeira vez (vazio = tudo). Aceita data relativa no padrão do Elastic: `now-30d/d` (meia-noite de 30 dias atrás).
- O modelo aceita formatos: `{{watermark|yyyy-MM-dd'T'HH:mm:ss}}`, `{{now-1d/d|epoch_millis}}`, `{window_start}`/`{window_end}`. Detalhes em **Convenções (padrão Elastic)**.

A marca d'água só é usada nos modos **acrescentar** e **atualizar por chave**. Veja **Modos de gravação e incremental** para editar, zerar ou fazer carga completa.

### Recursos avançados (aba Avançado (JSON))

A aba mostra a configuração completa. Use para:

| Chave | Para que serve |
| --- | --- |
| `detail` | **duas etapas**: o endpoint devolve só IDs e a plataforma busca os detalhes em lotes (ex.: CrowdStrike: `devices-scroll` → `entities/devices`) |
| `body` | corpo da requisição POST (ex.: a consulta GraphQL do Tanium) |
| `headers` | cabeçalhos extras para todas as chamadas |
| `flatten_level` | quantos níveis de objetos viram colunas (padrão 1; 0 = só o primeiro nível) |
| `merge_keys` | chaves padrão do conector para o modo atualizar |
| `max_pages`, `max_retries`, `timeout`, `verify_ssl` | limites e TLS |
| `rate_limit_per_min` | máximo de chamadas por minuto (respeite o limite da ferramenta) |

### Resiliência

- **429 (limite)** e **erros 5xx**: espera e tenta de novo (até 5 vezes), respeitando `Retry-After` (em segundos ou data HTTP), `X-RateLimit-Reset`, `X-Rate-Limit-Reset` e `RateLimit-Reset`.
- **Limite preventivo**: quando a API avisa que restam 0 chamadas (`X-RateLimit-Remaining: 0`), o conector espera o reset **antes** de levar um 429.
- **Falha de rede**: tenta de novo com espera crescente. Uma requisição que **não é idempotente** (POST que cria algo, como pedir uma exportação) não é repetida se a resposta não chegou: evita pedidos duplicados. Endpoints POST de busca podem marcar `"idempotent": true`.
- **Rastreio**: toda chamada leva `X-Opaque-Id: lakehouse-connector` (ou o `opaque_id` do conector) e um `traceparent` (W3C), para a equipe da ferramenta achar as chamadas da plataforma nos logs dela.
- **Executar só alguns endpoints**: o botão **Só alguns…** aceita a sintaxe multi-alvo: `hosts*,-hosts_antigos`.
- **Retomada**: cada página é salva no storage antes de ir para a tabela, e uma falha continua da última página salva, sem chamar a API de novo nem duplicar. Veja **Execução das ingestões**.
- O extrator guarda na memória só a página atual: uma API com milhões de registros não estoura a memória.

### Executar, acompanhar e corrigir

- **Executar** na lista roda o incremental. Na aba **Gravação e incremental** há também **Carga completa**.
- **Execuções** mostra cada rodada: status, quem pediu, início, fim, registros, páginas, o progresso ao vivo e os botões **Pausar**, **Continuar**, **Cancelar**, **Retomar do checkpoint** e **Reprocessar**. **Detalhes** abre o checkpoint de cada endpoint e o **Log**.
- A marca d'água de um endpoint só anda depois que tudo dele foi gravado na tabela.
- A aba **Execução** define memória e CPU do extrator, o tamanho de cada carga, quantas execuções da mesma ferramenta rodam juntas e quantos dias as páginas brutas ficam guardadas.

### Versões

Toda alteração salva cria uma versão (v1, v2…), com autor e data. Na aba **Versões**, **Reverter para esta** volta a configuração de uma versão anterior (e cria uma nova versão com ela).

### Como os dados chegam na tabela

Cada registro da API vira uma linha:

- campos simples viram colunas com o tipo certo (número, texto, verdadeiro/falso);
- objetos aninhados viram colunas com `_` (ex.: `os.name` → `os_name`);
- listas e objetos mais profundos ficam como texto JSON;
- nomes de colunas são limpos (minúsculas, sem espaços nem pontos);
- colunas extras de controle:

| Coluna | Conteúdo |
| --- | --- |
| `_source` | nome do conector |
| `_stream` | nome do endpoint |
| `_batch_id` | identificador da execução |
| `_ingested_at` | data e hora em que a linha chegou |
| `_raw` | o JSON original completo do registro |
| `_snapshot_date` | só no modo foto diária: o dia da foto |

## Integrações de segurança e padrões de cada ferramenta

Além dos modelos de inventário (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, ServiceNow, Red Hat, BigFix), a plataforma traz modelos prontos para as ferramentas de segurança mais comuns. Cada uma tem suas regras de autenticação, paginação e limite de chamadas: o modelo já vem com elas, e a caixa **Padrão da API** no editor do conector resume o essencial.

| Categoria | Ferramenta | Autenticação | Endpoints (tabelas) | Paginação |
| --- | --- | --- | --- | --- |
| SIEM e logs | Elastic Security / Elasticsearch | API key (`Authorization: ApiKey …`) | alertas, eventos_processo | search_after + PIT |
| SIEM e logs | Microsoft Sentinel (Log Analytics, KQL) | Entra ID | incidentes, alertas | janela de tempo |
| EDR e XDR | SentinelOne Singularity | API token (`ApiToken …`) | agentes, ameacas | cursor |
| EDR e XDR | Palo Alto Cortex XDR | cabeçalhos (padrão) ou avançada (hash com nonce) | endpoints, incidentes | offset com início e fim |
| EDR e XDR | Sophos Central | OAuth2 + descoberta da região (`whoami`) | endpoints, alertas | cursor |
| Gestão de vulnerabilidades | Tenable VM (Tenable.io) | cabeçalho `X-ApiKeys` | ativos, vulnerabilidades | exportação assíncrona |
| Gestão de vulnerabilidades | Rapid7 InsightVM | básica | ativos, vulnerabilidades_catalogo | página |
| Nuvem | Wiz | OAuth2 (GraphQL) | issues, vulnerabilidades | cursor no corpo |
| Nuvem | AWS Security Hub | AWS Signature V4 | findings | cursor (`NextToken`) |
| Nuvem | Azure Resource Graph | Entra ID | recursos, recomendacoes_defender | cursor (`$skipToken`) |
| Identidade | Microsoft Entra ID e Intune (Graph) | Entra ID | dispositivos_intune, usuarios, alertas_seguranca | próxima URL (`@odata.nextLink`) |
| Identidade | Okta | API token (`SSWS …`) | usuarios, log_sistema | header Link |
| Identidade | Cisco Duo (Admin API) | assinatura HMAC | usuarios, log_autenticacao | cursor e offset |
| E-mail | Proofpoint TAP | básica | mensagens e cliques bloqueados e permitidos | janela de tempo (máx. 1 h) |
| Segurança de código | GitHub Advanced Security | bearer | code_scanning, dependabot, segredos | header Link |
| Segurança de código | Snyk | API token | issues | próxima URL |
| CMDB e inventário | Jamf Pro | OAuth2 | computadores | página |
| Inteligência de ameaças | MISP | chave no header `Authorization` | indicadores | página |
| Inteligência de ameaças | CISA KEV | nenhuma (público) | kev | — |
| Inteligência de ameaças | NVD (NIST) | chave opcional (`apiKey`) | cves | janela de tempo (máx. 120 dias) |
| Inteligência de ameaças | FIRST EPSS | nenhuma (público) | epss | offset |

### Regras que valem a pena saber

- **Elastic**: a busca profunda usa `search_after` com um **PIT** (ponto no tempo), que garante uma leitura consistente mesmo com índices recebendo dados. A plataforma abre o PIT, pagina e o fecha no fim. Os índices aceitam a **sintaxe multi-alvo** (`logs-*,-logs-teste*`).
- **Sentinel e Resource Graph**: a resposta vem em colunas e linhas separadas; a plataforma junta em registros normais.
- **Tenable**: o volume é alto, então a API trabalha com **exportação assíncrona** (pede, espera ficar pronta, baixa os pedaços). Pedir exportação não é repetido em caso de queda de rede, para não abrir exportações duplicadas.
- **Cortex XDR**: o padrão é a chave **standard** em cabeçalhos; a **avançada** assina cada chamada com nonce e horário. Os campos `x-xdr-auth-id` e a chave ficam no cofre.
- **Duo e AWS**: as requisições são **assinadas** (HMAC-SHA512 e Signature V4). O relógio do servidor precisa estar certo: diferença maior que 5 minutos faz a ferramenta recusar.
- **Proofpoint TAP e NVD**: as APIs limitam o tamanho do período por chamada (1 hora e 120 dias); a paginação por **janela de tempo** divide o período sozinha.
- **Okta, GitHub e Duo**: respeitam os cabeçalhos de limite (`X-Rate-Limit-Reset`, `X-RateLimit-Remaining`). O conector espera o reset antes de estourar o limite.
- **Wiz e Sophos**: o endereço da API depende da região do cliente. O Sophos descobre sozinho (`whoami`); no Wiz, informe o endpoint do seu tenant.
- **CISA KEV, NVD e EPSS** são públicos. Cruzados com Qualys, Tenable ou Defender, viram o indicador "vulnerabilidades exploradas e com alta probabilidade de exploração".

### Credenciais por ferramenta

| Tipo de credencial | Campos | Usado por |
| --- | --- | --- |
| `api_key` | `api_key` | Elastic, SentinelOne, Okta, Snyk, MISP, NVD |
| `api_key_pair` | `access_key`, `secret_key` | Tenable |
| `cortex` | `key_id`, `api_key` | Cortex XDR |
| `duo` | `integration_key`, `secret_key` | Cisco Duo |
| `aws` | `access_key_id`, `secret_access_key`, `session_token` (opcional) | AWS Security Hub |
| `oauth2_client` | `client_id`, `client_secret` | Sophos, Wiz, Jamf |
| `azure_ad` | `tenant_id`, `client_id`, `client_secret` | Sentinel, Graph, Resource Graph |
| `basic` | `username`, `password` | Rapid7, Proofpoint |
| `bearer` | `token` | GitHub |
| `eventhub` | `connection_string` | Azure Event Hubs (fluxos de eventos) |

Todas ficam no cofre (Azure Key Vault): o conector guarda só o nome da credencial.

> Versões de API mudam e cada tenant pode ter um endereço próprio. **Teste** o conector antes de ativar a agenda e ajuste caminhos e campos quando precisar.

## Arquivos e eventos

Em **Ingestão → Arquivos e eventos** ficam duas formas de trazer dados que não vêm de uma API:

- **Pasta de arquivos**: uma pasta que recebe arquivos (exportações JSON, CSV, Parquet, XML) vira uma tabela. Só os arquivos **novos** entram, cada um **uma única vez**. É o equivalente ao *Auto Loader* do Databricks.
- **Fluxo de eventos**: um *Event Hub* do Azure ou um tópico Kafka vira uma tabela atualizada continuamente.

### Pasta de arquivos

1. Crie um **volume** (veja **Volumes, descoberta e linhagem**) ou peça a um administrador um **local externo** apontando para a pasta do storage onde as ferramentas depositam os arquivos.
2. Clique em **Nova pasta de arquivos** e escolha um modelo: JSON, CSV, Parquet ou XML (o modelo XML já vem com `ReportHost` para arquivos `.nessus`).
3. Na aba **Pasta e formato**, informe a **pasta de origem** (ex.: `/Volumes/seguranca/landing/exportacoes/qualys`), o **padrão de nome** (ex.: `*.json`) e a **tabela de destino**.
4. **Testar conexão** lista os arquivos encontrados (nada é gravado).
5. Escolha agenda (cron) ou marque **Modo contínuo**.

#### Como funciona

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

### Fluxo de eventos (Event Hubs e Kafka)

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

## Execução das ingestões (zona de pouso)

Toda ingestão de API passa por uma **zona de pouso** no storage. Isso vale para todos os conectores de API, pequenos ou grandes: um conector que traz 20 GB do Qualys e um que traz 200 registros do CMDB seguem o mesmo caminho.

### Como funciona

1. **Extrator.** Chama a API página a página. Cada página é salva no storage como NDJSON comprimido (um registro por linha, gzip), em `_landing/connector_<id>/run_<execução>/<endpoint>/page-000001.json.gz`. Logo depois, o PostgreSQL guarda **de onde continuar** (o offset, a página, o cursor, o `search_after`, a janela de tempo ou a exportação em andamento). O extrator guarda na memória só a página atual, nunca a carga toda.
2. **Carregador Spark.** Lê as páginas salvas em paralelo e grava na tabela Delta em **lotes grandes** (padrão 1 GB). Cada página entra na tabela **uma única vez**.
3. **Marca d'água.** Só anda depois que tudo do endpoint foi gravado na tabela.

#### Se algo cair no meio

- **Falha da API, da rede ou do Spark:** a execução volta para a fila e tenta de novo em 1, 5 e 15 minutos (3 tentativas, ajustável). Cada tentativa **continua da última página salva**: não chama de novo o que já veio e não duplica linhas.
- **O extrator passou da memória definida:** ele é parado e retomado do checkpoint.
- **O servidor do ingestor caiu:** depois de 2 minutos sem sinal, outro ingestor pega a execução e continua do checkpoint.
- **Um lote caiu no meio da gravação:** as linhas daquele lote são apagadas (pelo `_batch_id`) e o lote é gravado de novo.

#### Substituir e foto do dia não deixam a tabela pela metade

Nos modos **Substituir tudo** e **Foto diária**, a tabela só é trocada **no fim**, numa gravação só. Durante a extração (e se ela falhar), quem consulta continua vendo a versão anterior inteira.

Nos modos **Acrescentar** e **Atualizar por chave**, os lotes entram à medida que chegam (a cada `Tamanho de cada carga`). Se você **cancelar** uma execução em Acrescentar, as linhas que ela já gravou nos endpoints não concluídos são removidas.

### Acompanhar e controlar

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

### Aba Execução do conector

| Campo | Padrão | Para quê |
| --- | --- | --- |
| Memória do extrator (MB) | 1024 | limite do extrator; passou, ele é parado e retomado do checkpoint |
| CPU do extrator | 1 | no AKS vira o limite do Job |
| Execuções simultâneas da ferramenta | 2 | vale para todos os conectores do mesmo modelo (ex.: todos os Qualys), para não estourar o limite da API |
| Tentativas automáticas | 3 | quantas vezes tenta de novo sozinho, sempre do checkpoint |
| Tamanho de cada carga (MB) | 1024 | Acrescentar/Atualizar: grava na tabela a cada N MB; Substituir/Foto: uma carga só no fim |
| Dias guardando as páginas brutas | 7 | permite reprocessar sem chamar a API; 0 apaga assim que termina |

A limpeza das páginas vencidas roda de hora em hora. Execuções na fila, rodando ou pausadas nunca têm as páginas apagadas.

### Onde roda

| Ambiente | Como cada execução roda |
| --- | --- |
| VMs (docker compose) | serviço **ingestor**: um processo próprio por execução. `LAKE_INGEST_SLOTS` (padrão 4) diz quantas ao mesmo tempo e `LAKE_INGEST_MEMORY_MB` (padrão 6144) quanta memória somadas. Para mais vazão: `docker compose up -d --scale ingestor=3` |
| AKS | um **Job do Kubernetes por execução**, com a memória e a CPU da aba Execução (`deploy/aks/35-ingestor.yaml`) |

O Dagster continua sendo o relógio: ele põe na fila os conectores cuja agenda venceu, e o ingestor executa. Vários ingestores podem rodar juntos sem pegar a mesma execução.

### Tamanho no storage

Páginas JSON comprimidas costumam ocupar de 10% a 20% do tamanho original: 20 GB de uma API viram de 2 a 4 GB por execução, guardados pelos dias de retenção.

## Modos de gravação e incremental

Esta é uma das decisões mais importantes de cada conector: **o que fazer com os dados que já estão na tabela** quando chega uma nova carga.

### Os quatro modos

| Modo | O que acontece na tabela | Bom para | Cuidado |
| --- | --- | --- | --- |
| **Acrescentar** | as linhas novas são somadas às que já existem | eventos, logs, alertas, detecções com data | sem incremental, cada execução duplica tudo |
| **Atualizar por chave** | quem já existe (mesma chave) é **atualizado**; quem é novo é **inserido**; nada duplica | inventários (hosts, máquinas, CIs do CMDB) | precisa da chave certa |
| **Foto diária** | guarda uma foto completa **por dia**; rodar de novo no mesmo dia substitui só a foto do dia | vulnerabilidades abertas, tendência ao longo do tempo, MTTR | a tabela cresce um dia por vez |
| **Substituir tudo** | a tabela inteira vira a última carga | listas de referência (knowledge base, catálogo de software) | o histórico fica só nas versões Delta |

#### Exemplo com os mesmos dados

Dia 1 a API devolve os hosts A e B. Dia 2 devolve A (alterado) e C.

| Modo | Tabela depois do dia 2 |
| --- | --- |
| Acrescentar | A, B, A', C (4 linhas) |
| Atualizar por chave | A', B, C (3 linhas: A foi atualizado) |
| Foto diária | dia 1: A, B · dia 2: A', C |
| Substituir tudo | A', C |

#### Qual escolher?

- "Quero sempre o estado atual de cada ativo, sem perder os que não vieram hoje" → **Atualizar por chave**.
- "Quero comparar como estava ontem, semana passada, mês passado" → **Foto diária**.
- "Cada registro é um acontecimento único que nunca muda" → **Acrescentar** (com incremental).
- "É uma lista pequena de referência que a API sempre manda inteira" → **Substituir tudo**.

### Onde configurar

- **Padrão do conector**: aba **Geral e destino → Modo de gravação padrão**.
- **Por endpoint**: aba **API e endpoints → Modo de gravação** em cada endpoint (sobrepõe o padrão).
- **Chaves**: quando o modo é **Atualizar por chave**, aparece o campo **Chaves para atualizar**. Informe a(s) coluna(s) que identificam o registro, separadas por vírgula (ex.: `device_id` ou `sys_id` ou `tenant, id`).

Dica: use **Testar este endpoint** para ver os nomes das colunas exatamente como vão ficar na tabela.

A plataforma **não deixa salvar** um endpoint em "atualizar por chave" sem chave, e se a chave não existir nos dados a execução falha com uma mensagem clara (em vez de duplicar em silêncio). Se a mesma chave aparecer duas vezes num lote, fica a última.

### Incremental e marca d'água

Nos modos **Acrescentar** e **Atualizar por chave**, se o endpoint tem incremental configurado:

1. Na primeira execução, a API devolve tudo (ou a partir do **valor inicial**).
2. O conector guarda o **maior valor** do campo de data recebido: a **marca d'água**.
3. Na próxima execução, pede à API só o que mudou **depois** da marca d'água.

**Foto diária** e **Substituir tudo** sempre trazem tudo (precisam da lista completa) e ignoram a marca d'água.

### Aba "Gravação e incremental"

Em cada conector salvo, essa aba mostra, por endpoint: modo, chaves, campo do incremental e a **marca d'água atual**. Nela você pode:

| Ação | Quando usar |
| --- | --- |
| **Executar incremental** | o normal; é o que as agendas fazem |
| **Carga completa** | ignora a marca d'água **só nesta execução** e busca tudo de novo. Com "atualizar por chave", nada duplica: serve para conferir e corrigir diferenças |
| **Editar a marca d'água** e **Salvar** | reprocessar a partir de uma data. Ex.: troque para `2026-11-01T00:00:00Z` e execute |
| **Zerar** | a próxima execução traz tudo desde o começo |

Toda mudança de marca d'água fica na auditoria (de qual valor para qual).

### Se uma carga vier errada

Como cada execução é uma versão Delta:

```sql
DESCRIBE HISTORY seguranca.bronze_cmdb.cmdb_ci_computer;     -- encontre a versão anterior à carga errada
RESTORE TABLE seguranca.bronze_cmdb.cmdb_ci_computer TO VERSION AS OF 41;
```

Depois ajuste a marca d'água para antes do problema e execute de novo.

### Mudando o modo de uma tabela que já tem dados

- **Acrescentar → Atualizar por chave**: se a tabela já tem duplicadas, limpe antes. Exemplo: `CREATE OR REPLACE TABLE c.s.t AS SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY id ORDER BY _ingested_at DESC) AS rn FROM c.s.t) WHERE rn = 1`, depois remova a coluna `rn` ou crie a nova tabela sem ela.
- **Qualquer modo → Foto diária**: crie uma tabela nova (mude a *tabela de destino*), porque a foto diária usa a partição `_snapshot_date`.
- **Qualquer modo → Substituir tudo**: na próxima execução a tabela é trocada pela carga; o que havia antes continua acessível pelo histórico.

### Mudança de colunas

Se a API passar a mandar campos novos, as colunas entram sozinhas na tabela. Colunas que deixarem de vir ficam vazias nas linhas novas. Para renomear ou mudar tipo, crie uma camada silver com o nome e o tipo que você quer.

## Pipelines declarativos

Um **pipeline** transforma as tabelas brutas (bronze) em tabelas limpas (silver) e indicadores (gold) a partir de um único texto SQL. Você declara **o que** cada tabela deve conter; a plataforma descobre a ordem, executa, valida a qualidade e registra a linhagem. É o equivalente ao *Delta Live Tables* do Databricks, com motor próprio.

Fica em **Ingestão → Pipelines**.

### Criar

1. **Novo pipeline**: nome, catálogo e schema de destino (onde as tabelas do pipeline são criadas).
2. Escreva a definição no editor (o botão **Exemplo** traz um pipeline completo). **Validar** confere a sintaxe, as dependências e mostra o grafo antes de salvar.
3. Escolha os **gatilhos**: agenda (cron), **depois de um conector** (roda quando a ingestão termina com sucesso) ou só manual.
4. Marque **Quarentena** para guardar as linhas descartadas pelas expectativas.

### A definição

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

### Expectativas (qualidade de dados)

`CONSTRAINT nome EXPECT (expressão) [ON VIOLATION …]`:

| Ação | O que acontece com as linhas que violam |
| --- | --- |
| (sem ON VIOLATION) | entram na tabela; a violação é só contada (aviso) |
| `DROP ROW` | são descartadas; com quarentena ligada, vão para `<tabela>_quarentena` com a coluna `_expectativas_violadas` |
| `FAIL UPDATE` | o dataset falha e **os que dependem dele não rodam**; o pipeline termina como *parcial* |

Uma linha viola quando a expressão dá **falso ou nulo**. A expressão não pode ter subconsulta.

### O grafo e as execuções

A tela do pipeline mostra o **grafo**: cada caixa é um dataset, com a barra colorida do status da última execução, o número de linhas e a qualidade. Linhas tracejadas indicam leitura em *streaming*. Clique numa caixa para ver:

- a tabela das expectativas (linhas que passaram e que violaram);
- **Atualizar a partir daqui**: roda só aquele dataset e os que dependem dele;
- **Zerar marca d'água** (streaming tables): a próxima execução reprocessa a origem inteira.

A aba **Execuções** lista cada rodada com o log; a aba **Qualidade** mostra a evolução de cada expectativa. **Executar** roda o incremental; **Recalcular tudo** (*full refresh*) recria todas as tabelas do zero.

### Segurança

O pipeline roda com as **permissões do dono**, pelo gateway SQL: GRANTs, filtros de linha e máscaras valem. Só o dono (ou um administrador) altera o pipeline, e toda alteração gera uma versão.

> Os dados de exemplo (Configurações → Dados de exemplo) criam o pipeline `exemplo_vulnerabilidades`, ligado aos conectores de demonstração: bom ponto de partida.

## Bancos de dados

A tela **Bancos de dados** cria conectores JDBC para **PostgreSQL, SQL Server, MySQL e Oracle**. A leitura roda no cluster Spark, direto do banco para a tabela Delta, sem passar pela plataforma.

### Criar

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

### Desempenho

- Sem coluna de partição, a leitura usa uma conexão só. Com coluna numérica e faixa, o Spark abre várias conexões em paralelo (8 por padrão).
- Use incremental para tabelas grandes que mudam pouco.
- O usuário do banco precisa só de leitura nas tabelas usadas.

> O PostgreSQL entra aqui **apenas como fonte**. Nenhum dado analítico é gravado no PostgreSQL da plataforma.

## Cofres e credenciais

Senhas e chaves das ferramentas ficam **somente no Azure Key Vault**. A plataforma guarda apenas o **nome** do segredo e o lê na hora de usar, sem nunca mostrá-lo de volta.

### Conectar o Azure Key Vault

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

### Criar uma credencial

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

### Rotacionar (trocar a senha)

**Editar / rotacionar** → preencha só os campos novos → Salvar. O novo valor vai para o Key Vault e vale **na próxima execução** de todos os conectores que usam a credencial. Trocar o segredo direto no portal do Azure tem o mesmo efeito.

### O que nunca acontece

- A API da plataforma **não devolve** valores de segredos, nem para administradores.
- Os valores **não aparecem** em logs de execução, na auditoria (ficam como `••••`) nem nos notebooks.
- A exportação de configuração leva só os **nomes** dos segredos.

Cada leitura de segredo para teste de conector fica registrada na auditoria.

## Storage

Define **onde** as tabelas Delta são gravadas.

### Cadastrar o ADLS Gen2

**Storage → Novo storage**:

| Campo | Exemplo |
| --- | --- |
| Conta de armazenamento | `stlakehouseprod` (com *hierarchical namespace* ativado) |
| Contêiner | `lake` |
| Caminho base | `prod` (opcional) |
| Autenticação | **Workload Identity do AKS** (recomendado) · Managed Identity · Service Principal (credencial do cofre) · Account key (credencial do cofre) |
| Padrão | novos catálogos usam este storage |

A identidade precisa da função **Storage Blob Data Contributor** no contêiner.

### Acesso dos notebooks aos arquivos (modo governado)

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

### Como as pastas ficam organizadas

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

### E os outros armazenamentos do Azure?

| Serviço | Uso na plataforma |
| --- | --- |
| **ADLS Gen2** | todas as tabelas Delta |
| **Azure Files** | pasta dos notebooks (compartilhada entre JupyterHub e Dagster) |
| **Disk / Elastic SAN** | disco local dos workers Spark e do PostgreSQL |

## Acessos e permissões

A segurança tem **quatro camadas**, aplicadas sempre juntas no Editor SQL, nos notebooks, nos painéis e no Power BI:

1. **Perfil**: o que a pessoa pode fazer (ler, gravar, criar conectores, administrar).
2. **Privilégios (GRANT)**: sobre quais catálogos, schemas e tabelas o grupo pode agir.
3. **Filtro de linha**: quais linhas a pessoa vê (ex.: só a unidade dela).
4. **Máscara de coluna**: quais colunas aparecem escondidas (ex.: e-mail como `***`).

### Perfis

| Capacidade | Administrador | Dono de catálogo | Engenheiro de dados | Analista | Leitor de relatórios | Auditor |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| Ler dados no SQL e notebooks | ✓ | ✓ | ✓ | ✓ | | |
| Gravar dados (INSERT, MERGE, write) | ✓ | ✓ | ✓ | | | |
| Criar tabelas, views, schemas | ✓ | ✓ | ✓ | | | |
| Criar e editar conectores | ✓ | | ✓ | | | |
| Executar conectores | ✓ | ✓ | ✓ | | | |
| Criar e editar painéis | ✓ | ✓ | ✓ | ✓ | | |
| Ver painéis e usar Power BI | ✓ | ✓ | ✓ | ✓ | ✓ | |
| Criar filtros de linha e máscaras | ✓ | ✓ | | | | |
| Criar catálogos | ✓ | | | | | |
| Usuários, cofres, storage, configurações | ✓ | | | | | |
| Ler a auditoria | ✓ | | | | | ✓ |

A tabela completa e atualizada fica em **Acessos → Perfis**. O perfil sozinho **não dá acesso a dados**: ele diz o tipo de operação permitido. O acesso aos dados vem dos privilégios.

### Usuários

**Acessos → Usuários → Novo usuário**:

- **Usuário (login)**, nome, e-mail, **perfil**.
- **Senha**: deixe vazio para quem só entra por SSO.
- **Grupos**: de onde vêm os privilégios.
- **Atributos (JSON)**: informações usadas nos filtros de linha. Ex.: `{"unidade": "SP", "diretoria": "TI"}`.
- **Ativo**: desmarque para bloquear o acesso sem apagar o histórico.

Também nesta tela: **Desbloquear** (após tentativas erradas) e **Reiniciar MFA**.

### Grupos

**Acessos → Grupos**: nome, descrição, membros e, opcionalmente, o **Object ID do grupo no Entra ID**. Com o SSO ligado e o mapeamento configurado, quem entra pela Microsoft recebe os grupos automaticamente.

O grupo `admins` não pode ser removido.

### Privilégios

| Privilégio | Permite |
| --- | --- |
| `USE_CATALOG` | "entrar" no catálogo (necessário para qualquer acesso dentro dele) |
| `USE_SCHEMA` | "entrar" no schema |
| `SELECT` | ler |
| `MODIFY` | gravar (INSERT, MERGE, UPDATE, DELETE, write, OPTIMIZE) |
| `CREATE_TABLE` | criar tabelas e views no schema |
| `CREATE_SCHEMA` | criar schemas no catálogo |
| `MANAGE` | conceder acesso a outros, alterar metadados, remover e restaurar |
| `ALL_PRIVILEGES` | todos os anteriores |

#### Regra para ler uma tabela

O grupo precisa das **três** coisas:

```
USE_CATALOG no catálogo  +  USE_SCHEMA (no catálogo ou no schema)  +  SELECT (no catálogo, no schema ou na tabela)
```

Privilégios dados num nível valem para tudo abaixo. Por exemplo, `SELECT` no schema `seguranca.gold` vale para todas as tabelas do gold, inclusive as criadas depois.

**Donos** (o grupo dono do catálogo ou do schema) e **administradores** têm tudo, sem precisar de GRANT.

#### Conceder pela tela

Selecione o catálogo, schema ou tabela no **Catálogo** → aba **Acessos** → escolha o grupo, marque os privilégios, opcionalmente uma **data de expiração**, e clique em **Conceder**. Para retirar, clique em **Revogar**.

#### Conceder por SQL

```sql
GRANT USE_CATALOG, USE_SCHEMA ON CATALOG seguranca TO soc_sp;
GRANT SELECT ON SCHEMA seguranca.gold TO soc_sp;
GRANT MODIFY ON SCHEMA seguranca.bronze_tanium TO engenharia_dados;
REVOKE SELECT ON TABLE seguranca.gold.ativo_360 FROM soc_sp;
SHOW GRANTS ON SCHEMA seguranca.gold;
```

#### Views

Uma view é lida com as permissões **de quem consulta**: a pessoa precisa de `SELECT` na view **e** nas tabelas que ela usa. Filtros e máscaras das tabelas de origem continuam valendo.

### Pedidos de acesso

Quem não tem acesso pode pedir pela aba Acessos da tabela. O pedido aparece em **Acessos → Pedidos de acesso** para quem gerencia o objeto, que clica em **Aprovar** ou **Negar**. Na aprovação, a plataforma concede também o `USE_CATALOG` e o `USE_SCHEMA` necessários. Tudo fica na auditoria.

### Filtros de linha

Limitam **quais linhas** cada pessoa vê numa tabela. Configure no **Catálogo → tabela → Filtros de linha**:

| Campo | Exemplo |
| --- | --- |
| Nome | Somente a unidade do usuário |
| Expressão SQL | `unidade = {attr:unidade}` |
| Grupos isentos | gestores, admins |

Na expressão, use:

- `{user}`: o login de quem consulta. Ex.: `dono = {user}`.
- `{attr:nome}`: um atributo do usuário (cadastrado em Acessos → Usuários). Ex.: `unidade = {attr:unidade}`.
  Se o atributo for uma lista (`{"unidades": ["SP", "RJ"]}`), use `unidade IN {attr:unidades}`.
  Se a pessoa não tem o atributo, o valor vira vazio e ela não vê nenhuma linha (mais seguro).

Vários filtros na mesma tabela se somam (todos precisam ser verdadeiros). **Administradores não são filtrados.**

### Máscaras de coluna

**Acessos → Máscaras de coluna** define o que acontece com colunas marcadas com uma **tag** (a tag é colocada no Catálogo → Editar metadados):

| Tag | Expressão | Resultado |
| --- | --- | --- |
| `pii` | `'***'` | `***` |
| `confidencial` | `sha2(cast({col} as string), 256)` | um código: dá para contar e cruzar, não para ler |
| (exemplo) `parcial` | `concat(substr({col}, 1, 3), '***')` | `ana***` |

`{col}` representa a coluna original. Grupos isentos e administradores veem o valor real.

### Boas práticas

- Dê permissões a **grupos por função** (ex.: `soc_sp`, `gestores`, `engenharia_dados`), nunca a pessoas.
- Analistas costumam precisar só de `SELECT` no **gold**. O bronze fica com a engenharia.
- Use **expiração** para acessos temporários (auditorias, projetos).
- Faça uma revisão periódica: **Auditoria → Relatórios** mostra acessos negados e exportações.

## Painéis, métricas e alertas

Os painéis mostram indicadores e gráficos montados sobre as tabelas (normalmente as gold). **Cada pessoa vê o painel com as permissões dela**: se a Ana só pode ver a unidade SP, todos os números do painel dela consideram só SP.

### Métricas (camada semântica)

Uma **métrica** é um indicador definido **uma única vez** e reaproveitado em qualquer painel. Assim, "Cobertura de EDR" tem a mesma fórmula em todo lugar.

**Painéis → Métricas → Nova métrica**:

| Campo | Exemplo |
| --- | --- |
| Identificador | `cobertura_edr` |
| Rótulo | Cobertura de EDR |
| Formato | percentual |
| SQL | `SELECT avg(CASE WHEN tem_edr THEN 1 ELSE 0 END) AS value FROM seguranca.gold.ativo_360` |

O SQL deve devolver uma coluna chamada **`value`**.

### Criar um painel

1. **Painéis → Novo painel**, dê um nome.
2. **Editar → + Widget**.
3. Escolha o **tipo**, dê um **título** e defina a origem: **SQL** próprio ou uma **Métrica**.
4. **Pré-visualizar** para conferir; **Aplicar** para salvar.
5. Ajuste a posição: **coluna** (0 a 11), **linha**, **largura** (1 a 12) e **altura**. O painel tem 12 colunas de largura.
6. **Concluir edição**.

### Tipos de widget e formato dos dados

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

### Filtros globais

Em **Filtros e compartilhamento**, crie filtros (nome, rótulo e valor padrão). No SQL dos widgets, use `{{nome}}`:

```sql
SELECT hostname, cvss FROM seguranca.gold.vulnerabilidades_abertas
WHERE prioridade = {{prioridade}}
```

Quem vê o painel digita o valor no topo e clica em **Aplicar**. O valor entra sempre como texto entre aspas e escapado (não dá para "injetar" SQL). Filtro vazio vira `NULL`.

### Compartilhar

**Filtros e compartilhamento → Compartilhar com grupos**. Quem está nesses grupos vê o painel na lista. Só o dono e os administradores editam.

O **Leitor de relatórios** vê painéis compartilhados, mas não tem Editor SQL nem notebooks.

### Alertas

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

## Power BI e Excel

A plataforma publica **conjuntos de dados** que o Power BI lê pelo conector nativo **Feed OData**. O Excel lê pelo conector **Da Web** (CSV).

### Como funciona a segurança

- A pessoa entra com **o próprio usuário** e um **token de acesso pessoal** no lugar da senha (autenticação **Básica**).
- Os dados passam pelo gateway com as permissões **dessa pessoa**: GRANTs, filtros de linha e máscaras valem exatamente como no Editor SQL. Dois usuários abrindo o mesmo relatório podem ver números diferentes.
- Cada leitura fica na auditoria (ação `bi_read`).
- Para cortar o acesso do Power BI, basta revogar o token. A senha e o MFA não mudam.

### Publicar um conjunto de dados

**Configurações → Power BI → Publicar conjunto**:

| Campo | Exemplo | Observação |
| --- | --- | --- |
| Nome da tabela no Power BI | `ativos` | letras, números e `_` |
| Título | Ativos (360°) | |
| A partir de uma tabela | `seguranca.gold.ativo_360` | preenche o SQL |
| SQL | `SELECT * FROM seguranca.gold.ativo_360` | só `SELECT`; pode ter filtros, junções e agregações |
| Compartilhar com grupos | gestores, soc_sp | sem grupos = só o dono |
| Máximo de linhas | 2.000.000 | proteção contra cargas gigantes |

**Pré-visualizar** mostra as colunas com o tipo que o Power BI vai receber (texto, número inteiro, decimal, verdadeiro/falso, data, data e hora) e as primeiras linhas.

> Prefira publicar tabelas **gold**, já agregadas e prontas. O Power BI fica mais rápido e a regra de negócio fica num só lugar.

### Conectar o Power BI Desktop

1. Em **Configurações → Power BI**, clique em **Gerar token para o Power BI** e copie o token.
2. No Power BI Desktop: **Obter dados → Feed OData**.
3. Cole o endereço do feed: `https://<sua-plataforma>/api/bi/odata` (todas as tabelas que você pode ver) ou `.../api/bi/odata/<nome>` (uma só).
   Atalho: clique em **.pbids** ao lado do conjunto e dê dois cliques no arquivo baixado.
4. Autenticação: **Básica**. Usuário = seu login (ex.: `ana.souza`). Senha = o token (`lkp_...`).
5. Marque as tabelas e clique em **Carregar**.

Cada conjunto chega com uma coluna `_linha` (número da linha, usada pelo protocolo OData). Pode ocultá-la no modelo.

### Atualização agendada no Power BI Service

1. Publique o relatório no Power BI Service.
2. **Configurações do modelo semântico → Credenciais da fonte de dados → Editar**: método **Básica**, mesmo usuário e token.
3. Se a plataforma está **na rede interna** (não acessível pela internet), instale o **gateway de dados local** (on-premises data gateway) numa máquina que acesse o endereço da plataforma e associe a fonte a ele.
4. Ative a **atualização agendada**.

Dica: crie um **usuário de serviço** (ex.: `svc_powerbi`, perfil Leitor de relatórios, no grupo certo) para relatórios corporativos, em vez de usar o token de uma pessoa.

### Excel

**Dados → Obter Dados → Da Web** → `https://<sua-plataforma>/api/bi/csv/<nome>` → **Básica** com usuário e token. O CSV vem separado por `;`.

### Limites e dicas

| Tema | Como funciona |
| --- | --- |
| Modo | **Importação** (o Power BI guarda uma cópia e atualiza na agenda). DirectQuery não é suportado. |
| Paginação | 50.000 linhas por página; o Power BI busca as páginas sozinho. |
| Filtros no Power Query | Filtros e ordenação **não são repassados** à plataforma: o feed responde "não suportado" se o Power BI tentar. Coloque os filtros no **SQL do conjunto** ou aplique no Power BI depois de carregar. |
| Cache | Durante uma atualização, a consulta roda uma vez e as páginas vêm de um cache de 10 minutos. |
| Mudou o SQL? | Atualize o modelo no Power BI para pegar colunas novas. |

### Erros comuns

| Mensagem | Causa | Solução |
| --- | --- | --- |
| 401 / credenciais inválidas | usou a senha em vez do token, token expirado ou revogado, ou usuário diferente do dono do token | gere um token novo e use seu login exato |
| 404 conjunto não encontrado | o conjunto não foi compartilhado com um grupo seu | peça ao dono para compartilhar |
| 403 sem permissão | seu grupo não tem `SELECT` nas tabelas do SQL | peça acesso no Catálogo |
| 501 não suportado | o Power Query tentou enviar um filtro ao servidor | remova o passo de filtro ou coloque o filtro no SQL do conjunto |
| Sem atualização no Service | plataforma interna sem gateway | instale e configure o gateway de dados local |

## Dados de exemplo

**Configurações → Dados de exemplo** cria uma empresa fictícia completa para conhecer a plataforma, treinar a equipe e testar o Power BI sem tocar em dados reais.

### Como gerar e remover

1. Informe a **quantidade de máquinas** (100 a 20.000; com 1.000 leva menos de um minuto).
2. Clique em **Gerar dados de exemplo** e acompanhe a barra e o log.
3. No fim, use os atalhos para os painéis, o catálogo e os conectores.
4. **Remover dados de exemplo** apaga tudo o que foi criado: catálogo `exemplo`, conectores, credenciais, painéis, métricas, alerta, consultas, conjuntos do Power BI, usuários e grupos de exemplo.

Só administradores geram e removem. Para gerar de novo, remova antes.

### O que acontece por baixo

Os dados passam pelo **mesmo caminho de um ambiente real**:

1. São criadas 6 credenciais e 6 conectores a partir dos **modelos reais** (ServiceNow CMDB, Tanium, Qualys, CrowdStrike, Defender, Trend Micro), apontando para endereços simulados (`demo-*.local`).
2. Cada conector roda pelo **motor real**: autenticação, paginação (cursor, próxima URL, offset), XML do Qualys, duas etapas do CrowdStrike, gravação em lotes. Só a **resposta das APIs** é simulada.
3. As camadas silver e gold são criadas por **SQL pelo gateway**, como um engenheiro faria. O SQL usado está no código (`demo.py`) e serve de modelo para o ambiente real.
4. São configurados grupos, usuários, permissões, filtro de linha, máscara, métricas, painéis, alerta, consultas salvas e conjuntos do Power BI.

Os CVEs são fictícios (`CVE-2099-xxxx`) para nunca serem confundidos com dados reais.

### A empresa fictícia

- 5 unidades: SP, RJ, MG, PR e BA.
- 72% estações (`WKS-SP-0001`) e 28% servidores (`SRV-RJ-0042`), com Windows, macOS e Linux.
- Criticidade de negócio por ativo: alta, média ou baixa.
- Cobertura típica: Tanium ~93%, Qualys ~88%, CrowdStrike ~88–95%, Defender ~72% (só Windows), Trend Micro ~40%.

#### Ruído proposital (para treinar a reconciliação)

| Problema | Como aparece |
| --- | --- |
| Nomes diferentes por ferramenta | `WKS-SP-0001` no CMDB, `wks-sp-0001.corp.exemplo.local` no Tanium e no Defender, `Wks-Sp-0001` no Trend Micro |
| Shadow IT | máquinas `DESKTOP-XXXX` vistas pelas ferramentas e ausentes do CMDB |
| Itens aposentados | registros com `install_status = 7` que continuam no CMDB |
| Duplicidade no CMDB | o mesmo nome cadastrado duas vezes (uma em minúsculas, sem série) |
| Série ausente | ~3% dos itens sem número de série |
| IP divergente | IP do CMDB diferente do IP visto pelas ferramentas |
| Agente parado | ~5% dos agentes sem contato há 20 a 90 dias |
| Sem agente | ~1,5% das máquinas do CMDB sem nenhuma ferramenta |

### Tabelas criadas (catálogo `exemplo`)

| Tabela | O que tem |
| --- | --- |
| `bronze_cmdb.cmdb_ci_computer` / `cmdb_ci_server` | CIs do ServiceNow |
| `bronze_tanium.endpoints` | inventário do Tanium |
| `bronze_qualys.hosts` / `detections` / `knowledge_base` | ativos, detecções por host (lista em JSON) e base de vulnerabilidades |
| `bronze_crowdstrike.hosts` / `vulnerabilities` | hosts e vulnerabilidades do Spotlight |
| `bronze_defender.machines` / `machine_vulnerabilities` / `software` | Defender |
| `bronze_trendmicro.endpoints` | Trend Micro |
| `silver.cves` | um registro por CVE: título, CVSS, severidade, explorada |
| `silver.ativos` | **ativos reconciliados**: um registro por hostname, com o que cada ferramenta viu |
| `silver.vulnerabilidades` | um registro por ativo × CVE, juntando Qualys, CrowdStrike e Defender |
| `gold.ativo_360` | visão completa de cada ativo, com contagens de vulnerabilidades e **risco** |
| `gold.vulnerabilidades_abertas` | fila de correção com **prioridade P1–P4** |
| `gold.cobertura_unidade` | percentual de cobertura de cada ferramenta por unidade |
| `gold.qualidade_inventario` | lista de problemas do inventário |

### Usuários de exemplo (senha `Exemplo@2026`)

| Usuário | Perfil e grupo | O que mostra |
| --- | --- | --- |
| `exemplo.ana` | Analista, grupo `exemplo_soc_sp`, atributo `unidade = SP` | só vê a unidade SP; o e-mail do responsável aparece como `***`; não lê o bronze |
| `exemplo.gestor` | Leitor de relatórios, grupo `exemplo_gestores` | vê os painéis com todas as unidades; não tem Editor SQL |
| `exemplo.carlos` | Engenheiro de dados, grupo `exemplo_engenharia` | todos os privilégios no catálogo `exemplo` |

Entre com cada um para ver as permissões funcionando.

## Indicadores explicados

Esta seção explica, em linguagem simples, como cada indicador dos dados de exemplo é calculado. As mesmas fórmulas servem de ponto de partida para o ambiente real.

### Reconciliação de ativos (um ativo, várias ferramentas)

Cada ferramenta escreve o nome da máquina de um jeito. Para juntar tudo, o nome é **normalizado**: pega-se a parte antes do primeiro ponto e passa-se para maiúsculas.

```
wks-sp-0001.corp.exemplo.local  →  WKS-SP-0001
Wks-Sp-0001                     →  WKS-SP-0001
```

Depois, todos os registros com o mesmo nome normalizado viram **um ativo** em `silver.ativos`, com colunas dizendo quem o viu: `no_cmdb`, `tem_tanium`, `tem_crowdstrike`, `tem_qualys`, `tem_defender`, `tem_trendmicro`, e `ferramentas` (quantas ferramentas o viram).

A unidade e a criticidade vêm do **CMDB**. Ativos fora do CMDB ficam com unidade "Não identificada".

### Cobertura de EDR

> **Cobertura de EDR = ativos do CMDB com CrowdStrike, Defender ou Trend Micro ÷ total de ativos do CMDB**

Exemplo: 1.000 ativos no CMDB, 951 com pelo menos um EDR → **95,1%**.

A conta usa só ativos do CMDB porque são os que a empresa reconhece como seus. Os de fora aparecem em "Shadow IT".

### Severidade

Vem do CVSS (0 a 10) de cada CVE:

| CVSS | Severidade |
| --- | --- |
| 9,0 a 10 | crítica |
| 7,0 a 8,9 | alta |
| 4,0 a 6,9 | média |
| abaixo de 4 | baixa |

Uma vulnerabilidade é **explorada** quando a base do Qualys indica ataques ativos conhecidos (`Active_Attacks`).

### Vulnerabilidade aberta

O mesmo par **ativo × CVE** pode ser visto por até três ferramentas. Ele conta **uma vez** e está **aberto** se **qualquer** ferramenta ainda o vê aberto. A coluna `fontes` diz quem o viu (ex.: `crowdstrike, qualys`).

### Risco do ativo (0 a 100)

> **R = 100 × (1 − e^(−λ × S × C × X))**

| Símbolo | Significado | Valor |
| --- | --- | --- |
| λ (lambda) | sensibilidade da fórmula | 0,025 |
| S | soma dos CVSS das vulnerabilidades **abertas** do ativo | ex.: 9,8 + 7,5 + 5,0 = 22,3 |
| C | peso da criticidade do ativo | alta 1,5 · média 1,0 · baixa 0,7 |
| X | fator de exploração | 1,5 se tem alguma explorada aberta, senão 1,0 |

**Por que essa forma?** A curva `1 − e^(−x)` começa em 0, cresce rápido no início e vai **se aproximando de 100 sem passar**. Isso significa:

- um ativo sem vulnerabilidades tem risco 0;
- as primeiras vulnerabilidades graves aumentam muito o risco;
- acumular dezenas delas aproxima de 100, mas nunca "estoura" a escala.

**Exemplo completo**: servidor de criticidade **alta**, com três vulnerabilidades abertas (CVSS 9,8, 7,5 e 5,0), uma delas explorada.

```
S = 9,8 + 7,5 + 5,0 = 22,3
λ × S × C × X = 0,025 × 22,3 × 1,5 × 1,5 = 1,254
R = 100 × (1 − e^(−1,254)) = 100 × (1 − 0,285) = 71,5
```

O mesmo ativo com criticidade **baixa** e sem exploração: `0,025 × 22,3 × 0,7 × 1,0 = 0,390` → **R = 32,3**.

Para deixar a régua mais ou menos rigorosa, mude o λ: maior = os riscos sobem mais rápido.

### Prioridade de correção (P1 a P4)

Cada vulnerabilidade aberta recebe uma prioridade, nesta ordem (vale a primeira regra que bater):

| Prioridade | Regra | Leitura |
| --- | --- | --- |
| **P1** | explorada **e** ativo de criticidade alta | corrigir já |
| **P2** | severidade crítica **ou** explorada | próximos dias |
| **P3** | severidade alta | planejar no ciclo |
| **P4** | o restante | rotina |

### Dias em aberto

`dias_aberta` = hoje − data da primeira detecção (a mais antiga entre as ferramentas). Base para indicadores de SLA e envelhecimento.

### Qualidade do inventário

| Problema | Regra |
| --- | --- |
| Fora do CMDB (shadow IT) | visto por alguma ferramenta e ausente do CMDB |
| Sem nenhum agente | está no CMDB e nenhuma ferramenta o viu |
| Agente sem contato há mais de 15 dias | o agente com contato **mais antigo** desse ativo está parado há mais de 15 dias |
| IP divergente | IP do CMDB diferente do IP visto pelas ferramentas |
| Sem número de série | no CMDB sem série em nenhuma fonte |
| Duplicado no CMDB | mais de um registro ativo no CMDB para o mesmo nome |

### Cobertura por ferramenta e unidade

Para cada unidade: **ativos do CMDB vistos pela ferramenta ÷ ativos do CMDB da unidade × 100**. Mostra onde faltam agentes.

### Os dois painéis de exemplo

- **Visão executiva de vulnerabilidades**: ativos, cobertura de EDR, críticas abertas, risco médio, abertas por prioridade e unidade, por severidade, novas detecções por semana, risco por unidade × criticidade e a fila de correção com filtro de prioridade.
- **Cobertura e qualidade do inventário**: shadow IT, sem agente, agentes parados, exploradas abertas, cobertura por ferramenta e unidade, problemas de inventário e o detalhe de cada problema.

## Auditoria

Toda ação relevante vira um **evento** na trilha de auditoria. A trilha só aceita inclusões: nada é alterado ou apagado pela aplicação.

### O que é registrado

| Categoria | Exemplos |
| --- | --- |
| **acesso** | login, logout, falha de login, bloqueio, MFA, criação de token, troca de senha |
| **governança** | GRANT, REVOKE, pedidos e aprovações de acesso, filtros de linha, máscaras, usuários e grupos |
| **dados** | cada consulta SQL, célula de notebook, widget e leitura do Power BI: texto, tabelas usadas, linhas, duração; acessos negados |
| **estrutura** | criar, alterar e remover catálogos, schemas, tabelas e views |
| **conectores** | criar, alterar, executar, falhar, ajustar marca d'água, ler segredo para teste |
| **exportação** | download de CSV, exportação de auditoria e de configuração |
| **configuração** | cofres, credenciais, storage, painéis, configurações gerais, dados de exemplo |

Cada evento guarda: data e hora, usuário, grupos, IP, categoria, ação, objeto, resultado (sucesso, negado, erro) e detalhes. **Senhas, tokens e segredos nunca são gravados**: aparecem como `••••`.

### Integridade (encadeamento por hash)

Cada evento leva um "lacre": um código calculado a partir do próprio evento **e do lacre do evento anterior**. Se alguém alterar ou apagar um evento antigo direto no banco, a corrente de lacres quebra a partir dali.

O botão **Verificar integridade** recalcula toda a corrente e diz se está íntegra ou em qual evento quebrou.

### Consultar e exportar

- Filtros por categoria, usuário, ação, objeto e período. Clique num evento para ver todos os detalhes.
- **Exportar CSV** baixa o resultado filtrado (até 200 mil eventos).
- **Relatórios**: logins por usuário, acessos negados, exportações e consultas fora do horário (antes das 7h e depois das 20h), nos últimos 30 dias.

### Auditoria no Delta

De hora em hora, o orquestrador copia os eventos novos para a tabela **`system.audit.events`**. Assim é possível analisar a auditoria com SQL, notebooks e painéis como qualquer outra tabela, e ela fica guardada no lake. A retenção (Configurações → Retenção) só apaga do PostgreSQL eventos **já copiados** para o Delta.

## Configurações

| Aba | Quem vê | Para que serve |
| --- | --- | --- |
| **Minha conta** | todos | senha, MFA, tokens de acesso pessoal, sair de todos os dispositivos |
| **Aparência** | todos | tema (claro, escuro, temas de programador); o administrador define o padrão e o nome da plataforma |
| **Power BI** | quem vê painéis | conjuntos de dados e como conectar |
| **Segurança** | administradores | **verificação de segurança** e as regras de sessão, bloqueio, senha e MFA |
| **Endereço de acesso** | administradores | endereço público (https://…), hosts aceitos, forçar HTTPS, HSTS, proxies na frente |
| **Dados de exemplo** | administradores | gerar e remover o ambiente simulado |
| **Login (SSO Entra ID)** | administradores | login com a conta Microsoft |
| **Notificações** | administradores | SMTP para e-mail e webhook do Teams (alertas) |
| **Cluster** | administradores | workers, memória, linhas por resultado, desligamento de sessões ociosas |
| **Retenção** | administradores | dias de auditoria, bronze e histórico de consultas |
| **Exportar / importar** | administradores | levar a configuração de um ambiente para outro |

Cada alteração gera uma **versão**, com autor e data, no quadro **Histórico de alterações** ao lado, e pode ser revertida com um clique.

### Endereço de acesso

Por padrão a plataforma responde em `http://localhost:8080`. Para que as pessoas usem um nome como `https://lakehouse.empresa.com.br`:

1. **Aponte o nome para o servidor.** Na empresa, peça um registro DNS e um certificado HTTPS. Para testar só no seu computador, rode `./iniciar.sh endereco lakehouse.test` (Windows: `iniciar.bat endereco lakehouse.test`). O comando liga um proxy HTTPS (portas 443 e 8443), ajusta o `.env`, gera o certificado e mostra a linha para o arquivo *hosts*. No AKS, quem publica o nome é o Ingress.
2. **Informe o endereço** em **Configurações → Endereço de acesso → Endereço público** (o botão "Usar o endereço atual" preenche com o endereço da barra do navegador). Ele é usado nos links do login Microsoft, do Power BI, dos alertas e dos notebooks.
3. **Informe os proxies.** Se há um proxy na frente (Ingress, Application Gateway, o proxy do `endereco`), escolha quantos. Assim a auditoria grava o IP real de quem acessou. Sem proxy configurado, o cabeçalho `X-Forwarded-For` é ignorado, porque qualquer um poderia forjá-lo.
4. **Ligue as proteções** depois de testar:

| Proteção | O que faz |
| --- | --- |
| Aceitar só os endereços autorizados | a plataforma responde só pelo endereço público, pelos nomes da lista e pelos nomes internos (localhost e os serviços da própria plataforma). Outros nomes recebem "endereço não autorizado" (HTTP 421). Isso evita ataques que usam o cabeçalho *Host*. |
| Forçar HTTPS | quem chega por `http://` é redirecionado para o endereço `https://`. As chamadas internas entre os serviços continuam funcionando. |
| HSTS | o navegador grava que este endereço só funciona em HTTPS e passa a recusar `http://` por 1 ano. Ligue só quando o HTTPS estiver estável. |

O quadro **Como o servidor está vendo você** mostra o host, o protocolo e o IP que chegaram e ajuda a conferir a configuração. A tela avisa antes de salvar uma regra que bloquearia o endereço que você está usando.

Para voltar ao localhost: `./iniciar.sh endereco remover` e apague o endereço público na tela.

### Login com a conta Microsoft (Entra ID)

1. No **portal do Azure → Entra ID → Registros de aplicativo → Novo registro**.
2. **URI de redirecionamento** (Web): `https://<sua-plataforma>/api/auth/oidc/callback` (a tela mostra o endereço exato, montado a partir do **endereço público**).
3. Em **Certificados e segredos**, crie um **segredo do cliente** e guarde-o como credencial no cofre da plataforma (tipo `oauth2_client`, campo client secret).
4. Em **Configuração de token**, adicione a declaração **groups** se quiser sincronizar grupos.
5. Na plataforma, **Configurações → Login (SSO)**:

| Campo | Valor |
| --- | --- |
| Habilitar SSO | marcado |
| Issuer | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| Client ID | ID do aplicativo registrado |
| Client secret | a credencial criada no passo 3 |
| Perfil padrão | perfil de quem entra pela primeira vez (ex.: Analista) |
| Mapeamento de grupos | `{"<object-id-do-grupo-no-Entra>": "soc_sp"}` |

Na tela de login aparece o botão **Entrar com Microsoft**. Quem entra pela primeira vez é criado com o perfil padrão; os grupos mapeados são atualizados a cada login.

### Notificações

- **E-mail**: servidor SMTP, porta (587 com STARTTLS), usuário, senha (credencial do cofre) e remetente.
- **Teams**: crie um *Incoming Webhook* (ou fluxo do Workflows) no canal e guarde a URL como credencial; escolha-a aqui. Alertas sem destino próprio usam esse webhook.

### Exportar e importar configuração

- **Exportar** gera um JSON com configurações, cofres, credenciais (só os nomes dos segredos), storage e conectores. **Nenhuma senha sai.**
- **Importar** cria no outro ambiente as credenciais (apontando para segredos com o mesmo nome no cofre de lá) e os conectores, que chegam **desativados** para revisão.

Fluxo típico: monte e teste em desenvolvimento → exporte → importe em produção → revise URLs e ative.

## Segurança da plataforma

Esta seção resume os requisitos de segurança que a plataforma atende, como conferi-los e o roteiro para levar a plataforma para produção.

### Verificação de segurança

**Configurações → Segurança** abre com a **verificação de segurança**: a plataforma confere a própria instalação e dá uma nota de 0 a 100.

- **Vermelho (corrigir):** risco real, como segredo padrão, senha conhecida ou trilha de auditoria quebrada.
- **Amarelo (atenção):** recomendação que ainda não foi seguida.
- **Verde:** item atendido.

Cada item diz o que foi encontrado e como corrigir; o botão **Abrir** leva direto à configuração. Com `LAKE_ENV=prod`, vários avisos passam a contar como falha. Cada verificação fica registrada na auditoria.

| Área | O que é conferido |
| --- | --- |
| Servidor | segredo das sessões (`LAKE_JWT_SECRET`) diferente do padrão e longo; chave mestra (`LAKE_MASTER_KEY`) definida; ambiente |
| Endereço | acesso por HTTPS; HTTPS forçado e HSTS; restrição de hosts |
| Login | contas com senha inicial ou de exemplo; MFA de administradores e demais usuários; quantidade de administradores; política de senha; bloqueio por tentativas; duração da sessão; contas paradas há mais de 90 dias |
| Tokens | tokens pessoais sem validade, com mais de 1 ano ou sem uso há mais de 90 dias |
| Segredos | cofre local de desenvolvimento em uso; credenciais vencendo |
| Dados | storage local em vez de ADLS; conectores sem verificação de certificado; dados de exemplo instalados |
| Auditoria | integridade da corrente de lacres; atraso da cópia para o Delta; retenção mínima de 365 dias |

### Requisitos atendidos

| Requisito | Como a plataforma atende |
| --- | --- |
| Senhas guardadas com segurança | só o *hash* bcrypt fica no banco; a senha nunca é gravada nem aparece nos logs |
| Política de senha | tamanho mínimo, maiúscula, minúscula, número, símbolo; recusa senhas comuns e com o nome de usuário; validade opcional |
| Troca no primeiro acesso | senha criada ou redefinida por um administrador precisa ser trocada pela pessoa |
| Força bruta | bloqueio da conta após N erros e limite de tentativas por endereço IP; o tempo de resposta não revela se o usuário existe |
| Segundo fator (MFA) | TOTP (Microsoft/Google Authenticator), obrigatório para administradores ou para todos; sem MFA cadastrado, a sessão só serve para cadastrá-lo |
| Sessão | token curto renovado só com uso; encerramento por inatividade; duração máxima; **Sair** invalida o token na hora; "sair de todos os dispositivos"; troca de senha, mudança de perfil, desativação e redefinição de MFA encerram as sessões da pessoa |
| Token fora da URL | a sessão vai só no cabeçalho `Authorization`; o login Microsoft devolve um código de uso único (60 s), trocado pela sessão sem passar pela URL |
| Login Microsoft (OIDC) | `state` assinado e preso ao navegador por cookie (protege contra CSRF de login), `nonce` conferido, emissor e audiência validados; usuário desativado não entra |
| Menor privilégio | perfis com capacidades separadas; GRANTs por catálogo, schema e tabela; filtros de linha; máscaras de coluna; tudo aplicado também no Power BI e nos notebooks |
| Segredos | ficam no Azure Key Vault; a plataforma guarda só o nome do segredo e nunca devolve o valor pela tela ou pela API |
| Tokens pessoais | só o *hash* fica no banco; o token aparece uma única vez e vence em no máximo 1 ano |
| Transporte | HTTPS (Ingress, proxy da empresa ou `./iniciar.sh endereco`), redirecionamento forçado e HSTS configuráveis |
| Cabeçalhos do navegador | Content-Security-Policy (só scripts da própria plataforma; a plataforma não pode ser embutida em outros sites), X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy, isolamento de origem (COOP/CORP) e `Cache-Control: no-store` nas respostas da API |
| Cabeçalho *Host* | restrição opcional aos endereços autorizados |
| IP real na auditoria | `X-Forwarded-For` lido só a partir dos proxies configurados e da direita para a esquerda (os valores da esquerda podem ser forjados) |
| Conectores (SSRF) | bloqueio dos serviços de metadados da nuvem (que entregariam as credenciais da identidade do pod), dos endereços link-local e da própria máquina; redes internas da empresa continuam liberadas |
| Auditoria íntegra | trilha só-append com encadeamento por hash, verificável na tela e copiada para o Delta |
| Produção à prova de descuido | com `LAKE_ENV=prod` a API **não sobe** se o segredo das sessões, a chave mestra ou a senha inicial do administrador estiverem no padrão, e a documentação interativa da API (`/api/docs`) fica desligada |
| Notebooks | o JupyterHub recebe um token de 2 minutos que a API não aceita para outras chamadas; dentro do notebook valem as permissões da pessoa |

### Roteiro para produção

1. `LAKE_ENV=prod` e segredos fortes no Key Vault: `LAKE_JWT_SECRET`, `LAKE_MASTER_KEY`, `LAKE_ADMIN_PASSWORD` e a senha do PostgreSQL.
2. Publicar com HTTPS e informar o endereço público; marcar os proxies; ligar a restrição de hosts, o HTTPS forçado e o HSTS.
3. Ligar o login Microsoft (SSO) e exigir MFA dos administradores locais.
4. Trocar a senha do administrador inicial e não usar os dados de exemplo.
5. Usar o Azure Key Vault para os segredos e o ADLS Gen2 para as tabelas, com *soft delete*.
6. Rodar a **verificação de segurança** e zerar os itens vermelhos.
7. Revisar uma vez por mês: contas paradas, tokens sem uso, credenciais vencendo e o relatório de acessos negados da auditoria.

## Convenções (padrão Elastic)

A plataforma segue as convenções de API do Elasticsearch em todo lugar onde elas se aplicam: quem já usa Elastic, Kibana ou as APIs dele encontra as mesmas regras.

### Datas relativas (date math)

Valem nos parâmetros e no valor inicial dos conectores e nas janelas de tempo:

| Expressão | Significado |
| --- | --- |
| `now` | agora (UTC) |
| `now-1d` | 24 horas atrás |
| `now-1d/d` | meia-noite de ontem (`/d` arredonda para o início do dia) |
| `now/M` | início do mês atual |
| `now-1M/M` | início do mês passado |
| `now/d+8h` | hoje às 8h |
| `2026-01-31\|\|+1M/d` | um mês depois de 31/01, arredondado para o dia (28/02) |

Unidades: `y` ano, `M` mês, `w` semana, `d` dia, `h`/`H` hora, `m` minuto, `s` segundo. Atenção: `M` maiúsculo é mês e `m` minúsculo é minuto.

### Marcadores nos conectores

| Marcador | Vira |
| --- | --- |
| `{watermark}` | a última marca d'água, como chegou da API |
| `{{watermark\|yyyy-MM-dd}}` | a marca d'água no formato indicado |
| `{{now-1d/d}}` | a data relativa, em ISO 8601 UTC (`2026-12-05T00:00:00Z`) |
| `{{now-1h\|epoch_millis}}` | a data em milissegundos desde 1970 (vira número, não texto) |
| `{window_start}` · `{window_end}` | início e fim da janela atual (paginação por janela de tempo) |

Formatos: `epoch_second`, `epoch_millis` ou padrão Java (`yyyy-MM-dd`, `yyyy-MM-dd'T'HH:mm:ss.SSSXXX`).

### Unidades de tempo e tamanho

- Tempo: `500ms`, `30s`, `5m`, `2h`, `1d` (ex.: `timeout` do conector, `window` da janela de tempo, `pit_keep_alive`).
- Tamanho: `512kb`, `500mb`, `2gb`, em potências de 1024 (ex.: tamanho por lote na ingestão de arquivos).

### Vários alvos de uma vez (multi-alvo)

Onde a plataforma aceita uma lista de nomes (endpoints em **Só alguns…**, tabelas da manutenção, índices do Elastic):

| Expressão | Seleciona |
| --- | --- |
| `hosts,vulnerabilidades` | exatamente esses dois |
| `hosts*` | tudo que começa com `hosts` |
| `*,-system.*` | tudo, menos o catálogo `system` |
| `gold.*,-gold.tmp*` | o schema gold, menos as tabelas que começam com `tmp` |

A exclusão (`-`) só afeta o que veio **antes** dela: `gold.tmp*,-gold.tmp1,gold.*` inclui `gold.tmp1` de novo pelo último item. Nomes que começam com `_` ou `.` (ocultos) só entram com curinga se forem citados.

### Agendas (cron)

Além do cron de 5 campos (`0 6 * * 1-5`), toda agenda aceita o cron do Elastic/Quartz, com segundos e `?`: `0 0 6 ? * MON-FRI` é convertido para `0 6 * * 1-5`. Os segundos são ignorados (a menor resolução é 1 minuto).

### Rastreio de requisições

- **Chamadas da plataforma para as APIs**: levam `X-Opaque-Id: lakehouse-connector` (ou o `opaque_id` do conector) e um `traceparent` (padrão W3C). Peça à equipe da ferramenta para procurar esse identificador nos logs dela.
- **Chamadas para a API da plataforma**: mande `X-Opaque-Id` (ex.: o nome do seu script) e, se tiver, um `traceparent`. A resposta devolve os dois, e eles ficam registrados no detalhe de cada evento da auditoria: dá para achar tudo o que um script ou uma requisição fez.

### Números grandes

Inteiros maiores que 2^53 (IDs de alguns sistemas) chegam ao navegador como **texto**, para não perder dígitos (o JavaScript arredonda números grandes). Na tabela Delta eles continuam numéricos.

## Desempenho

A tela **Administração → Desempenho** reúne o acelerador nativo do Spark, o comparativo de consultas e a manutenção das tabelas.

### Acelerador nativo (experimental)

O Databricks acelera consultas com o **Photon**, que é proprietário. A alternativa aberta são aceleradores que trocam operadores do Spark por versões nativas vetorizadas:

| Acelerador | Motor | Situação |
| --- | --- | --- |
| **DataFusion Comet** (Apache) | Rust (Apache DataFusion) | jar publicado no Maven Central para Spark 4.0; instalado pela própria imagem |
| **Gluten + Velox** (Apache, incubação) | C++ (Velox, da Meta) | informe a URL de um pacote compatível com Spark 4.0 |

O que o acelerador não souber executar volta sozinho para o Spark normal: o resultado é o mesmo, muda só o tempo. Ganho típico em consultas analíticas (varredura de Parquet, filtros, agregações, joins): **1,5× a 3×**. Consultas pequenas podem não ganhar nada.

#### Ligar

No arquivo `.env` do servidor:

```
LAKE_ACCELERATOR_BUILD=comet        # ou gluten (com LAKE_GLUTEN_JAR_URL=...)
```

e rode `./iniciar.sh atualizar` (a imagem do Spark é reconstruída). Para desligar sem reconstruir: `LAKE_ACCELERATOR=off` e `./iniciar.sh atualizar`. A memória fora do heap usada pelo acelerador é ajustável em `LAKE_ACCELERATOR_OFFHEAP` (padrão `2g` por executor).

> É **experimental**: compare as consultas importantes nesta tela antes de deixar ligado em produção.

#### Comparar uma consulta

Cole uma consulta de leitura e clique em **Comparar Spark × acelerado**. A plataforma:

1. confere suas permissões (a consulta passa pelo gateway, como no Editor SQL);
2. roda uma vez para aquecer e depois *n* vezes com o acelerador **desligado** e *n* vezes **ligado**, na mesma sessão;
3. descarta o resultado (não trafega pela rede) e mostra a mediana de cada modo, o ganho (ex.: **2,1×**) e quantos operadores do plano viraram nativos;
4. lista os operadores que **ficaram no Spark**, para saber o que limitou o ganho.

Sem acelerador instalado, a tela mede só o Spark padrão (útil para comparar duas versões de uma consulta).

### Manutenção diária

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

## Orquestração e agendas

O **Dagster** (`http://localhost:3000`) é o relógio da plataforma. Você não precisa configurar nada nele: tudo é definido pelas telas, e ele executa.

### O que ele faz sozinho

| Rotina | Frequência | O que faz |
| --- | --- | --- |
| Conectores | verifica a cada 30 s | põe na fila os conectores cuja agenda venceu e os de arquivos e eventos em **modo contínuo** (de novo assim que a anterior termina). Quem executa a fila é o serviço **ingestor** (veja **Execução das ingestões**) |
| Pipelines | verifica a cada 30 s | dispara pipelines pela agenda, quando o conector de origem termina com sucesso, ou pelo botão Executar |
| Alertas | a cada 1 min | avalia os alertas cuja agenda venceu |
| Notebooks agendados | a cada 1 min | roda notebooks com papermill |
| Consultas agendadas | a cada 1 min | materializa consultas salvas que têm agenda e tabela de destino (definidas pela API) |
| Manutenção | todo dia às 02:00 | `OPTIMIZE` (compacta arquivos pequenos, com `ZORDER BY` pelas colunas de clusterização) e `VACUUM` nas tabelas Delta escolhidas em Desempenho (padrão: todas menos `system`) |
| Tabelas de sistema | de hora em hora (minuto 15) | atualiza `system.access`, `system.lineage`, `system.ingestion` e `system.information` |
| Exportar auditoria | de hora em hora (minuto 5) | copia eventos novos para `system.audit.events` |
| Retenção | todo dia às 03:30 | aplica os prazos de Configurações → Retenção |

No Dagster dá para ver cada execução, o log detalhado e as falhas dos pipelines, notebooks e rotinas. As execuções de conectores ficam em **Ingestão → Execuções**, com progresso, pausa, cancelamento e retomada.

### Agendas (cron)

As agendas usam o formato **cron**, com 5 campos: `minuto hora dia-do-mês mês dia-da-semana`. Os horários são de Brasília.

| Agenda | Significado |
| --- | --- |
| `0 */2 * * *` | a cada 2 horas, no minuto 0 |
| `15 */4 * * *` | a cada 4 horas, no minuto 15 |
| `30 6 * * *` | todo dia às 6h30 |
| `0 6 * * 1-5` | de segunda a sexta às 6h |
| `*/15 * * * *` | a cada 15 minutos |
| `0 7 1 * *` | dia 1 de cada mês às 7h |

Dicas: espalhe os conectores em minutos diferentes para não sobrecarregar as APIs e respeite o limite de chamadas de cada ferramenta.

## Operação e manutenção

### Iniciar, parar e acompanhar

| Ação | Mac / Linux | Windows |
| --- | --- | --- |
| Subir tudo | `./iniciar.sh` | `iniciar.bat` |
| Parar (dados ficam) | `./iniciar.sh parar` | `iniciar.bat parar` |
| Reiniciar | `./iniciar.sh reiniciar` | `iniciar.bat reiniciar` |
| Ver os serviços | `./iniciar.sh status` | `iniciar.bat status` |
| Acompanhar logs | `./iniciar.sh logs api` (ou `frontend`, `jupyterhub`…) | `iniciar.bat logs api` |
| Atualizar depois de mudar o código | `./iniciar.sh atualizar` | `iniciar.bat atualizar` |
| Zerar tudo (pede confirmação) | `./iniciar.sh resetar` | `iniciar.bat resetar` |
| Acessar por um nome com HTTPS | `./iniciar.sh endereco lakehouse.test` | `iniciar.bat endereco lakehouse.test` |
| Voltar para localhost | `./iniciar.sh endereco remover` | `iniciar.bat endereco remover` |

#### O comando `endereco`

Liga um proxy HTTPS (Caddy) na frente da plataforma (porta 443) e dos notebooks (porta 8443) e ajusta o `.env`:

- `LAKE_PUBLIC_URL=https://<nome>` e `LAKE_JUPYTERHUB_URL=https://<nome>:8443`;
- as portas 8080 e 8000 passam a aceitar só conexões da própria máquina (quem vem da rede passa pelo proxy);
- 1 proxy confiável, para a auditoria gravar o IP real.

O certificado vem de uma autoridade local criada pelo proxy. O script salva essa autoridade em `lakehouse-ca.crt` e mostra o comando que a torna confiável no Mac, no Linux ou no Windows. Sem isso, o navegador mostra um aviso de certificado, que dá para aceitar em testes. Para usar o **certificado da empresa**, coloque `certificado.pem` (com a cadeia completa) e `chave.pem` na pasta `certs/` antes de rodar o comando.

O nome precisa apontar para o computador: o script oferece acrescentar `127.0.0.1 <nome>` ao arquivo *hosts* no Mac e no Linux; no Windows ele mostra a linha. Outras máquinas precisam de um registro DNS ou da mesma linha com o IP do computador. No Mac, evite nomes terminados em `.local`, que ficam lentos por causa do Bonjour; prefira `.test` ou o domínio da empresa.

Serviços: `frontend` (telas e gateway, porta 8080), `api`, `ingestor` (extratores dos conectores), `postgres`, `spark-master`, `spark-worker`, `spark-connect`, `dagster-webserver`, `dagster-daemon`, `jupyterhub`. A API não tem porta própria: tudo chega a ela pelo `frontend`, que serve as telas e encaminha `/api`.

O código segue a mesma divisão:

| Pasta | Conteúdo |
| --- | --- |
| `frontend/` | telas (React + TypeScript) e o gateway Nginx |
| `backend/api/` | API (FastAPI) |
| `backend/orchestrator/` | orquestrador (Dagster) |
| `backend/ingestor/` | extratores retomáveis dos conectores (pool nas VMs, Job por execução no AKS) |
| `backend/jupyterhub/` | notebooks (JupyterHub) |
| `backend/spark/` | imagem do Spark (Delta, ADLS, JDBC, Kafka, acelerador) |
| `backend/libs/lakecore/` | biblioteca comum do backend: modelos, gateway SQL, permissões, conectores, pipelines |
| `backend/libs/lakehouse_nb/` | biblioteca usada dentro dos notebooks e pelo orquestrador |

| Endereço | Serviço |
| --- | --- |
| `http://localhost:8080` | plataforma |
| `http://localhost:3000` | Dagster |
| `http://localhost:8081` | Spark (master) |
| `http://localhost:4040` | Spark Connect (consultas em andamento) |
| `http://localhost:8000` | JupyterHub (aberto pela tela Notebooks) |
| `https://<nome>` e `https://<nome>:8443` | plataforma e notebooks pelo proxy HTTPS (`endereco`) |

### O arquivo `.env`

Criado na primeira execução do script, com segredos novos.

| Variável | Para que serve |
| --- | --- |
| `LAKE_JWT_SECRET` | assina as sessões. Trocar desloga todo mundo. |
| `LAKE_MASTER_KEY` | cifra o cofre local e o segredo do Service Principal. **Guarde uma cópia**: sem ela, esses segredos não abrem. |
| `LAKE_ADMIN_USER` / `LAKE_ADMIN_PASSWORD` | administrador criado na primeira subida |
| `POSTGRES_PASSWORD` | senha do PostgreSQL local |
| `SPARK_WORKERS`, `SPARK_WORKER_CORES`, `SPARK_WORKER_MEMORY` | tamanho do Spark local |
| `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | acesso ao Azure no Mac (Service Principal) |
| `LAKE_ADLS_ACCOUNT` | conta ADLS configurada direto no Spark (os notebooks herdam) |
| `LAKE_PUBLIC_URL`, `LAKE_JUPYTERHUB_URL` | endereço padrão da plataforma e dos notebooks (a tela Endereço de acesso tem prioridade) |
| `LAKE_HOSTNAME`, `COMPOSE_PROFILES`, `LAKE_HTTP_BIND`, `LAKE_TRUSTED_PROXIES` | preenchidos pelo comando `endereco` |
| `LAKE_ENV` | `dev` ou `prod`; em `prod` a API recusa subir com segredos padrão |
| `LAKE_HUB_API_TOKEN` | chave interna para a plataforma ver o estado e reiniciar o servidor de notebook de cada usuário (gerada sozinha) |
| `LAKE_ACCELERATOR_BUILD`, `LAKE_GLUTEN_JAR_URL`, `LAKE_ACCELERATOR`, `LAKE_ACCELERATOR_OFFHEAP` | acelerador nativo do Spark (veja **Desempenho**) |

### Backup

| O que | Como |
| --- | --- |
| Banco da aplicação | `docker compose exec postgres pg_dump -U lake lake > backup.sql` (em produção, use o backup automático do Azure Database for PostgreSQL) |
| Tabelas Delta | ficam no ADLS: ative *soft delete* e versionamento na conta de armazenamento |
| Segredos | ficam no Key Vault: ative *soft delete* e proteção contra exclusão |
| `.env` | guarde uma cópia num cofre de senhas |

### Recursos recomendados

- Mac de desenvolvimento: 6 CPUs e 12 GB de RAM para o Docker (OrbStack → Settings; Docker Desktop → Resources).
- Pouca memória? Reduza `SPARK_WORKERS` para 1 e `SPARK_WORKER_MEMORY` para `3g` no `.env`.
- Produção: AKS com executores Spark sob demanda (1 a 20 pods), veja `deploy/aks` e o README.

## Solução de problemas

| Sintoma | Causa provável | O que fazer |
| --- | --- | --- |
| O script diz que o Docker não está rodando | OrbStack/Docker Desktop fechado | abra o aplicativo, espere ficar pronto e rode de novo |
| "permissão negada" ao rodar `./iniciar.sh` no Mac | o arquivo perdeu a permissão de execução no zip | `chmod +x iniciar.sh` ou `bash iniciar.sh` |
| A plataforma demora a responder na primeira vez | o primeiro build baixa imagens e compila | normal, leva de 10 a 20 minutos; acompanhe com `logs` |
| Erro de criação de tabelas ao subir (`duplicate key … pg_type`) | versões antigas criavam o banco em dois processos ao mesmo tempo | corrigido: a criação agora espera a vez; rode `atualizar` |
| "sessão expirada" / "Sessão encerrada por inatividade" | tempo sem uso passou do limite (padrão 30 min) ou a sessão passou de 12 h | entre de novo; o administrador ajusta os tempos em Configurações → Segurança |
| "sessão encerrada; entre de novo" | a senha foi trocada, o perfil mudou, alguém clicou em "sair de todos os dispositivos" ou o MFA foi redefinido | entre de novo |
| A tela pede para trocar a senha ou cadastrar o MFA | senha definida pelo administrador, senha vencida ou MFA obrigatório | conclua a etapa; só então as telas são liberadas |
| "muitas tentativas a partir deste endereço" | muitas senhas erradas a partir do mesmo IP | aguarde 10 minutos |
| "endereço não autorizado para esta plataforma" (HTTP 421) | a restrição de hosts está ligada e o nome usado não está na lista | acesse pelo endereço público ou por `http://localhost:8080` na própria máquina e corrija a lista em Endereço de acesso |
| Navegador avisa "certificado não confiável" | proxy local com certificado da autoridade do Caddy | torne `lakehouse-ca.crt` confiável (o comando aparece ao rodar `endereco`) ou use o certificado da empresa em `certs/` |
| Login Microsoft: "o retorno do login não corresponde a este navegador" | o login foi aberto em outra aba/navegador ou demorou mais de 10 minutos | clique de novo em "Entrar com Microsoft" |
| API não sobe e o log diz "configuração insegura para produção" | `LAKE_ENV=prod` com segredo, chave ou senha padrão | defina `LAKE_JWT_SECRET`, `LAKE_MASTER_KEY` e `LAKE_ADMIN_PASSWORD` |
| Conector: "destino bloqueado por segurança" | a URL aponta para metadados da nuvem, link-local ou a própria máquina | corrija a URL; se a API for mesmo local, marque "Permitir localhost" na aba de configuração do conector |
| "usuário bloqueado temporariamente" | 5 senhas erradas | espere 15 min ou peça desbloqueio ao administrador |
| Tabela não aparece no Catálogo | falta `USE_CATALOG`/`USE_SCHEMA`/`SELECT` | peça acesso; veja **Acessos e permissões** |
| Notebook em branco ou girando | endereço diferente do configurado, ou servidor travado ao subir | veja **O notebook não carrega?** em Notebooks; no servidor, `./iniciar.sh atualizar` |
| Editor SQL sem botão de nova consulta | versão antiga da tela | atualize (`./iniciar.sh atualizar`) e recarregue a página: há **+ Nova consulta** e abas |
| Arquivo não entra na tabela | já foi ingerido (mesmo nome), padrão de nome não bate ou falhou 3 vezes | botão **Arquivos** do conector: veja o status e o erro; **Tentar de novo** |
| Notebook: "sem credencial da plataforma para …" | storage no modo governado e leitura direta de arquivos pelo `spark` | leia com `sql()`/`table()` do `lakehouse_nb`, que entrega o acesso temporário |
| "sem permissão SELECT em …" | falta privilégio | peça acesso pela aba Acessos da tabela |
| "seu perfil não permite…" | o perfil não tem a capacidade | peça ao administrador outro perfil |
| "tabela sem catálogo e schema" | nome incompleto sem `USE` | use `catalogo.schema.tabela` ou `USE` antes |
| Painel mostra números menores que o esperado | filtro de linha da sua unidade | é o comportamento correto; um gestor isento vê tudo |
| Coluna aparece como `***` | coluna com tag de máscara | só grupos isentos veem o valor real |
| Conector: HTTP 401 | credencial errada ou sem permissão na ferramenta | teste a credencial; confira o tipo e os escopos do client na ferramenta |
| Conector: HTTP 403 | o client da API não tem o escopo daquele endpoint | dê o escopo de leitura na ferramenta (ex.: Hosts: Read no CrowdStrike) |
| Conector: HTTP 429 | limite de chamadas da ferramenta | o conector espera e tenta de novo; reduza "limite por minuto" ou espalhe as agendas |
| Conector: "chave … não existe nos dados" | nome de chave diferente do nome da coluna | use **Testar este endpoint** e copie o nome exato (minúsculas, `_`) |
| Conector: "atualizar por chave exige tabelas Delta" | ambiente sem Delta (só em testes) | use `LAKE_TABLE_FORMAT=delta` (padrão) |
| Conector traz registros a menos | marca d'água adiantada | edite ou zere a marca d'água, ou faça **Carga completa** |
| Conector duplica linhas | modo "acrescentar" sem incremental | mude para "atualizar por chave" ou configure o incremental |
| Execução parada "na fila" | todas as vagas ocupadas, limite da ferramenta atingido ou serviço `ingestor` parado | veja o motivo em **Ingestão → Execuções**; confira `./iniciar.sh logs ingestor` |
| "o extrator passou do limite de memória" | página muito grande para a memória definida | aumente a memória na aba **Execução**; a execução continua do checkpoint |
| "nova tentativa automática" no log | falha da API, da rede ou do Spark | nada a fazer: a execução continua da última página salva; depois das tentativas, use **Retomar do checkpoint** |
| Reprocessar não aparece | páginas brutas já apagadas pela retenção | aumente os dias de retenção na aba **Execução** para as próximas execuções |
| Cofre: "não foi possível listar" | identidade sem função no Key Vault | dê *Key Vault Secrets User/Officer* à identidade |
| Storage: teste falha com 403 | identidade sem função no contêiner | dê *Storage Blob Data Contributor* |
| Notebook não abre | servidor do notebook subindo ou token expirado | aguarde alguns segundos e recarregue a tela Notebooks |
| Power BI: 401 | usou a senha em vez do token | use usuário + token `lkp_…` |
| Power BI: 501 | filtro no Power Query | coloque o filtro no SQL do conjunto |
| Alerta não dispara | alerta pausado, SQL sem coluna `value` ou sem webhook/SMTP | ative, ajuste o SQL e configure as notificações |
| "Verificar integridade" acusa quebra | evento da auditoria alterado direto no banco | investigue o evento indicado; restaure o banco a partir do backup se necessário |

## Glossário

| Termo | Significado |
| --- | --- |
| **ADLS Gen2** | Azure Data Lake Storage: armazenamento de arquivos do Azure feito para grandes volumes |
| **API** | interface que uma ferramenta oferece para outros sistemas buscarem dados |
| **Bronze / Silver / Gold** | camadas de dados: bruto, tratado e pronto para o negócio |
| **Carga completa** | busca todos os dados da fonte, ignorando a marca d'água |
| **Catálogo** | o nível mais alto da organização dos dados (ex.: `seguranca`) |
| **CMDB** | base de ativos de TI da empresa (ex.: ServiceNow) |
| **Conector** | configuração que busca dados de uma API ou banco e grava numa tabela |
| **Credencial** | referência a um segredo guardado no Key Vault |
| **Cron** | formato de agenda com 5 campos (minuto, hora, dia, mês, dia da semana) |
| **CVE / CVSS** | identificador de uma vulnerabilidade / nota de gravidade de 0 a 10 |
| **Dagster** | orquestrador que executa as rotinas nos horários definidos |
| **Delta Lake** | formato de tabela com versões, MERGE e evolução de colunas |
| **EDR** | antivírus de nova geração que detecta e responde a ameaças (CrowdStrike, Defender, Trend Micro) |
| **Endpoint (de API)** | um endereço específico da API que devolve um tipo de dado (ex.: hosts) |
| **Entra ID** | o serviço de identidade da Microsoft (antigo Azure AD) |
| **Gateway SQL** | a parte da plataforma que confere permissões e aplica filtros e máscaras em toda consulta |
| **GRANT / REVOKE** | conceder / retirar um privilégio de um grupo |
| **JDBC** | padrão de conexão com bancos de dados relacionais |
| **Key Vault** | cofre de segredos do Azure |
| **Marca d'água** | o último valor de data recebido; a próxima execução busca só o que veio depois |
| **Máscara de coluna** | regra que esconde o valor de colunas marcadas (ex.: `***`) |
| **MERGE / upsert** | atualizar o que existe e inserir o que é novo, pela chave |
| **MFA** | autenticação em dois fatores (senha + código do celular) |
| **Notebook** | documento com células de código, texto e gráficos (JupyterLab) |
| **OData** | protocolo de dados que o Power BI lê nativamente |
| **Perfil** | conjunto de capacidades de um usuário (o que ele pode fazer) |
| **PySpark** | Spark usado a partir do Python |
| **Schema** | o nível intermediário: agrupa tabelas dentro de um catálogo |
| **Shadow IT** | equipamento usado na rede que não está cadastrado no CMDB |
| **Spark** | motor de processamento distribuído para grandes volumes |
| **Spark Connect** | forma de usar o Spark remotamente, com uma sessão isolada por pessoa |
| **SSO** | login único com a conta corporativa |
| **Token de acesso pessoal** | chave `lkp_…` que substitui a senha em integrações |
| **View** | consulta salva que se comporta como uma tabela |
| **Workload Identity** | identidade do Azure dada a um pod do AKS, sem chaves salvas |
