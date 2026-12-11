# Visão geral

A plataforma Lakehouse junta numa só tela tudo o que é preciso para trabalhar com grandes volumes de dados:

- **buscar** dados de APIs (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, CMDB, Elastic, Sentinel, Tenable e mais 20 ferramentas, ou qualquer API REST), de bancos de dados, de pastas de arquivos e de fluxos de eventos;
- **transformar** com pipelines declarativos que validam a qualidade dos dados;
- **guardar** esses dados em tabelas organizadas e versionadas no Azure Data Lake;
- **analisar** com SQL ou com notebooks Python (PySpark);
- **publicar** indicadores em painéis, alertas e no Power BI;
- **controlar** quem vê o quê e **registrar** tudo o que acontece.

## Como as peças se encaixam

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

## Conceitos que aparecem em todo o manual

### Catálogo, schema e tabela

Os dados são organizados em três níveis, como pastas dentro de pastas:

```
catálogo  →  schema  →  tabela
seguranca →  gold    →  ativo_360        (nome completo: seguranca.gold.ativo_360)
```

- **Catálogo**: um grande assunto ou área (ex.: `seguranca`, `infra`, `financeiro`).
- **Schema**: um agrupamento dentro do catálogo. Costuma separar a origem ou a camada (ex.: `bronze_tanium`, `silver`, `gold`).
- **Tabela**: os dados propriamente ditos. Pode ser também uma **view**, que é uma consulta salva que se comporta como tabela.

### Camadas bronze, silver e gold (arquitetura medalhão)

| Camada | O que tem | Quem usa |
| --- | --- | --- |
| **Bronze** | o dado como veio da API, sem tratamento, mais o JSON original | engenheiros de dados |
| **Silver** | dado limpo, com nomes padronizados, sem duplicidades, cruzando fontes | engenheiros e analistas |
| **Gold** | tabelas prontas para responder perguntas de negócio (indicadores, filas, rankings) | analistas, painéis, Power BI |

O caminho normal é: **conector → bronze → (SQL ou notebook) → silver → gold → painéis e Power BI**.

### Delta Lake

Todas as tabelas são do formato **Delta**. Na prática isso traz três vantagens:

1. **Histórico de versões**: cada gravação vira uma versão. Dá para ver o que mudou (`DESCRIBE HISTORY`) e voltar atrás (`RESTORE`).
2. **Atualização por chave**: dá para atualizar registros que já existem sem duplicar (comando `MERGE`).
3. **Evolução de esquema**: se a API passar a mandar uma coluna nova, ela entra na tabela sozinha.

### Perfil, grupo e privilégio

São três ideias diferentes que trabalham juntas:

- **Perfil** diz **o que a pessoa pode fazer** na plataforma (ex.: analista só lê; engenheiro também grava e cria conectores).
- **Grupo** junta pessoas (ex.: `soc_sp`, `gestores`).
- **Privilégio** diz **sobre quais dados** um grupo pode agir (ex.: o grupo `soc_sp` pode ler o schema `seguranca.gold`).

Permissões são sempre dadas a **grupos**, nunca a pessoas. Para dar acesso a alguém, coloque a pessoa no grupo certo.

## Mapa das telas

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
