# Catálogo

O Catálogo é o "explorador de arquivos" dos dados. À esquerda fica a árvore **catálogo → schema → tabela**; à direita, os detalhes do que estiver selecionado.

Você só enxerga na árvore o que tem permissão de usar. Se uma tabela não aparece, provavelmente falta acesso (veja **Pedir acesso** abaixo).

## Buscar uma tabela

Digite parte do nome na caixa **Buscar tabela…** no topo da árvore. A árvore se abre mostrando só o que combina.

## Criar catálogo e schema

- **Novo catálogo** (só administradores): informe nome, descrição, **grupo dono** e, se quiser, um storage diferente do padrão.
- **Novo schema** (engenheiros e donos): escolha o catálogo e dê um nome.

Regras para nomes: letras minúsculas, números e `_`, começando por letra. Exemplos: `seguranca`, `bronze_tanium`, `gold`.

> O **grupo dono** de um catálogo tem todos os privilégios nele e em tudo o que está dentro, e pode conceder acesso aos outros grupos.

Também dá para criar pelo Editor SQL: `CREATE CATALOG seguranca` e `CREATE SCHEMA seguranca.gold`.

Tabelas normalmente **não são criadas aqui**: elas nascem quando um conector grava pela primeira vez, ou com `CREATE TABLE ... AS SELECT` no Editor SQL ou com `write()` nos notebooks.

## Detalhes de uma tabela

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

## Tags de coluna e máscaras

Tags são etiquetas nas colunas. Duas já vêm configuradas como máscaras:

| Tag | Efeito para quem não está isento |
| --- | --- |
| `pii` | o valor aparece como `***` |
| `confidencial` | o valor aparece como um código (hash SHA-256): dá para contar e cruzar, mas não para ler |

Exemplo: marque a coluna `responsavel_email` com `pii`. A partir daí, analistas veem `***` no Editor SQL, nos notebooks, nos painéis e no Power BI. Quem está num grupo isento (e os administradores) vê o valor real.
Para criar outras máscaras, veja **Acessos → Máscaras de coluna**.

## Histórico e voltar uma versão

A aba **Histórico** lista as versões. Para voltar a tabela a uma versão anterior (por exemplo, depois de uma carga errada), use no Editor SQL:

```sql
DESCRIBE HISTORY seguranca.bronze_crowdstrike.hosts;          -- veja o número da versão boa
RESTORE TABLE seguranca.bronze_crowdstrike.hosts TO VERSION AS OF 12;
```

`RESTORE` exige o privilégio `MANAGE` na tabela.

## Pedir acesso

Se você vê a tabela mas não consegue ler as linhas, ou precisa gravar nela:

1. Abra a tabela e vá na aba **Acessos**.
2. Escolha um dos **seus grupos**, o privilégio (`SELECT` para ler, `MODIFY` para gravar) e escreva uma justificativa.
3. Clique em **Pedir acesso**. O dono do catálogo vê o pedido em **Acessos → Pedidos de acesso** e aprova ou nega.

Ao aprovar, a plataforma já concede também o `USE_CATALOG` e o `USE_SCHEMA` necessários.
