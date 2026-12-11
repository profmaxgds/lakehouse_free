# Dados de exemplo

**Configurações → Dados de exemplo** cria uma empresa fictícia completa para conhecer a plataforma, treinar a equipe e testar o Power BI sem tocar em dados reais.

## Como gerar e remover

1. Informe a **quantidade de máquinas** (100 a 20.000; com 1.000 leva menos de um minuto).
2. Clique em **Gerar dados de exemplo** e acompanhe a barra e o log.
3. No fim, use os atalhos para os painéis, o catálogo e os conectores.
4. **Remover dados de exemplo** apaga tudo o que foi criado: catálogo `exemplo`, conectores, credenciais, painéis, métricas, alerta, consultas, conjuntos do Power BI, usuários e grupos de exemplo.

Só administradores geram e removem. Para gerar de novo, remova antes.

## O que acontece por baixo

Os dados passam pelo **mesmo caminho de um ambiente real**:

1. São criadas 6 credenciais e 6 conectores a partir dos **modelos reais** (ServiceNow CMDB, Tanium, Qualys, CrowdStrike, Defender, Trend Micro), apontando para endereços simulados (`demo-*.local`).
2. Cada conector roda pelo **motor real**: autenticação, paginação (cursor, próxima URL, offset), XML do Qualys, duas etapas do CrowdStrike, gravação em lotes. Só a **resposta das APIs** é simulada.
3. As camadas silver e gold são criadas por **SQL pelo gateway**, como um engenheiro faria. O SQL usado está no código (`demo.py`) e serve de modelo para o ambiente real.
4. São configurados grupos, usuários, permissões, filtro de linha, máscara, métricas, painéis, alerta, consultas salvas e conjuntos do Power BI.

Os CVEs são fictícios (`CVE-2099-xxxx`) para nunca serem confundidos com dados reais.

## A empresa fictícia

- 5 unidades: SP, RJ, MG, PR e BA.
- 72% estações (`WKS-SP-0001`) e 28% servidores (`SRV-RJ-0042`), com Windows, macOS e Linux.
- Criticidade de negócio por ativo: alta, média ou baixa.
- Cobertura típica: Tanium ~93%, Qualys ~88%, CrowdStrike ~88–95%, Defender ~72% (só Windows), Trend Micro ~40%.

### Ruído proposital (para treinar a reconciliação)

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

## Tabelas criadas (catálogo `exemplo`)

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

## Usuários de exemplo (senha `Exemplo@2026`)

| Usuário | Perfil e grupo | O que mostra |
| --- | --- | --- |
| `exemplo.ana` | Analista, grupo `exemplo_soc_sp`, atributo `unidade = SP` | só vê a unidade SP; o e-mail do responsável aparece como `***`; não lê o bronze |
| `exemplo.gestor` | Leitor de relatórios, grupo `exemplo_gestores` | vê os painéis com todas as unidades; não tem Editor SQL |
| `exemplo.carlos` | Engenheiro de dados, grupo `exemplo_engenharia` | todos os privilégios no catálogo `exemplo` |

Entre com cada um para ver as permissões funcionando.

# Indicadores explicados

Esta seção explica, em linguagem simples, como cada indicador dos dados de exemplo é calculado. As mesmas fórmulas servem de ponto de partida para o ambiente real.

## Reconciliação de ativos (um ativo, várias ferramentas)

Cada ferramenta escreve o nome da máquina de um jeito. Para juntar tudo, o nome é **normalizado**: pega-se a parte antes do primeiro ponto e passa-se para maiúsculas.

```
wks-sp-0001.corp.exemplo.local  →  WKS-SP-0001
Wks-Sp-0001                     →  WKS-SP-0001
```

Depois, todos os registros com o mesmo nome normalizado viram **um ativo** em `silver.ativos`, com colunas dizendo quem o viu: `no_cmdb`, `tem_tanium`, `tem_crowdstrike`, `tem_qualys`, `tem_defender`, `tem_trendmicro`, e `ferramentas` (quantas ferramentas o viram).

A unidade e a criticidade vêm do **CMDB**. Ativos fora do CMDB ficam com unidade "Não identificada".

## Cobertura de EDR

> **Cobertura de EDR = ativos do CMDB com CrowdStrike, Defender ou Trend Micro ÷ total de ativos do CMDB**

Exemplo: 1.000 ativos no CMDB, 951 com pelo menos um EDR → **95,1%**.

A conta usa só ativos do CMDB porque são os que a empresa reconhece como seus. Os de fora aparecem em "Shadow IT".

## Severidade

Vem do CVSS (0 a 10) de cada CVE:

| CVSS | Severidade |
| --- | --- |
| 9,0 a 10 | crítica |
| 7,0 a 8,9 | alta |
| 4,0 a 6,9 | média |
| abaixo de 4 | baixa |

Uma vulnerabilidade é **explorada** quando a base do Qualys indica ataques ativos conhecidos (`Active_Attacks`).

## Vulnerabilidade aberta

O mesmo par **ativo × CVE** pode ser visto por até três ferramentas. Ele conta **uma vez** e está **aberto** se **qualquer** ferramenta ainda o vê aberto. A coluna `fontes` diz quem o viu (ex.: `crowdstrike, qualys`).

## Risco do ativo (0 a 100)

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

## Prioridade de correção (P1 a P4)

Cada vulnerabilidade aberta recebe uma prioridade, nesta ordem (vale a primeira regra que bater):

| Prioridade | Regra | Leitura |
| --- | --- | --- |
| **P1** | explorada **e** ativo de criticidade alta | corrigir já |
| **P2** | severidade crítica **ou** explorada | próximos dias |
| **P3** | severidade alta | planejar no ciclo |
| **P4** | o restante | rotina |

## Dias em aberto

`dias_aberta` = hoje − data da primeira detecção (a mais antiga entre as ferramentas). Base para indicadores de SLA e envelhecimento.

## Qualidade do inventário

| Problema | Regra |
| --- | --- |
| Fora do CMDB (shadow IT) | visto por alguma ferramenta e ausente do CMDB |
| Sem nenhum agente | está no CMDB e nenhuma ferramenta o viu |
| Agente sem contato há mais de 15 dias | o agente com contato **mais antigo** desse ativo está parado há mais de 15 dias |
| IP divergente | IP do CMDB diferente do IP visto pelas ferramentas |
| Sem número de série | no CMDB sem série em nenhuma fonte |
| Duplicado no CMDB | mais de um registro ativo no CMDB para o mesmo nome |

## Cobertura por ferramenta e unidade

Para cada unidade: **ativos do CMDB vistos pela ferramenta ÷ ativos do CMDB da unidade × 100**. Mostra onde faltam agentes.

## Os dois painéis de exemplo

- **Visão executiva de vulnerabilidades**: ativos, cobertura de EDR, críticas abertas, risco médio, abertas por prioridade e unidade, por severidade, novas detecções por semana, risco por unidade × criticidade e a fila de correção com filtro de prioridade.
- **Cobertura e qualidade do inventário**: shadow IT, sem agente, agentes parados, exploradas abertas, cobertura por ferramenta e unidade, problemas de inventário e o detalhe de cada problema.
