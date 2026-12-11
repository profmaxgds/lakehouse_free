# Power BI e Excel

A plataforma publica **conjuntos de dados** que o Power BI lê pelo conector nativo **Feed OData**. O Excel lê pelo conector **Da Web** (CSV).

## Como funciona a segurança

- A pessoa entra com **o próprio usuário** e um **token de acesso pessoal** no lugar da senha (autenticação **Básica**).
- Os dados passam pelo gateway com as permissões **dessa pessoa**: GRANTs, filtros de linha e máscaras valem exatamente como no Editor SQL. Dois usuários abrindo o mesmo relatório podem ver números diferentes.
- Cada leitura fica na auditoria (ação `bi_read`).
- Para cortar o acesso do Power BI, basta revogar o token. A senha e o MFA não mudam.

## Publicar um conjunto de dados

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

## Conectar o Power BI Desktop

1. Em **Configurações → Power BI**, clique em **Gerar token para o Power BI** e copie o token.
2. No Power BI Desktop: **Obter dados → Feed OData**.
3. Cole o endereço do feed: `https://<sua-plataforma>/api/bi/odata` (todas as tabelas que você pode ver) ou `.../api/bi/odata/<nome>` (uma só).
   Atalho: clique em **.pbids** ao lado do conjunto e dê dois cliques no arquivo baixado.
4. Autenticação: **Básica**. Usuário = seu login (ex.: `ana.souza`). Senha = o token (`lkp_...`).
5. Marque as tabelas e clique em **Carregar**.

Cada conjunto chega com uma coluna `_linha` (número da linha, usada pelo protocolo OData). Pode ocultá-la no modelo.

## Atualização agendada no Power BI Service

1. Publique o relatório no Power BI Service.
2. **Configurações do modelo semântico → Credenciais da fonte de dados → Editar**: método **Básica**, mesmo usuário e token.
3. Se a plataforma está **na rede interna** (não acessível pela internet), instale o **gateway de dados local** (on-premises data gateway) numa máquina que acesse o endereço da plataforma e associe a fonte a ele.
4. Ative a **atualização agendada**.

Dica: crie um **usuário de serviço** (ex.: `svc_powerbi`, perfil Leitor de relatórios, no grupo certo) para relatórios corporativos, em vez de usar o token de uma pessoa.

## Excel

**Dados → Obter Dados → Da Web** → `https://<sua-plataforma>/api/bi/csv/<nome>` → **Básica** com usuário e token. O CSV vem separado por `;`.

## Limites e dicas

| Tema | Como funciona |
| --- | --- |
| Modo | **Importação** (o Power BI guarda uma cópia e atualiza na agenda). DirectQuery não é suportado. |
| Paginação | 50.000 linhas por página; o Power BI busca as páginas sozinho. |
| Filtros no Power Query | Filtros e ordenação **não são repassados** à plataforma: o feed responde "não suportado" se o Power BI tentar. Coloque os filtros no **SQL do conjunto** ou aplique no Power BI depois de carregar. |
| Cache | Durante uma atualização, a consulta roda uma vez e as páginas vêm de um cache de 10 minutos. |
| Mudou o SQL? | Atualize o modelo no Power BI para pegar colunas novas. |

## Erros comuns

| Mensagem | Causa | Solução |
| --- | --- | --- |
| 401 / credenciais inválidas | usou a senha em vez do token, token expirado ou revogado, ou usuário diferente do dono do token | gere um token novo e use seu login exato |
| 404 conjunto não encontrado | o conjunto não foi compartilhado com um grupo seu | peça ao dono para compartilhar |
| 403 sem permissão | seu grupo não tem `SELECT` nas tabelas do SQL | peça acesso no Catálogo |
| 501 não suportado | o Power Query tentou enviar um filtro ao servidor | remova o passo de filtro ou coloque o filtro no SQL do conjunto |
| Sem atualização no Service | plataforma interna sem gateway | instale e configure o gateway de dados local |
