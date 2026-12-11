# Orquestração e agendas

O **Dagster** (`http://localhost:3000`) é o relógio da plataforma. Você não precisa configurar nada nele: tudo é definido pelas telas, e ele executa.

## O que ele faz sozinho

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

## Agendas (cron)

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

# Operação e manutenção

## Iniciar, parar e acompanhar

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

### O comando `endereco`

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

## O arquivo `.env`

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

## Backup

| O que | Como |
| --- | --- |
| Banco da aplicação | `docker compose exec postgres pg_dump -U lake lake > backup.sql` (em produção, use o backup automático do Azure Database for PostgreSQL) |
| Tabelas Delta | ficam no ADLS: ative *soft delete* e versionamento na conta de armazenamento |
| Segredos | ficam no Key Vault: ative *soft delete* e proteção contra exclusão |
| `.env` | guarde uma cópia num cofre de senhas |

## Recursos recomendados

- Mac de desenvolvimento: 6 CPUs e 12 GB de RAM para o Docker (OrbStack → Settings; Docker Desktop → Resources).
- Pouca memória? Reduza `SPARK_WORKERS` para 1 e `SPARK_WORKER_MEMORY` para `3g` no `.env`.
- Produção: AKS com executores Spark sob demanda (1 a 20 pods), veja `deploy/aks` e o README.

# Solução de problemas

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

# Glossário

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
