# Acessos e permissões

A segurança tem **quatro camadas**, aplicadas sempre juntas no Editor SQL, nos notebooks, nos painéis e no Power BI:

1. **Perfil**: o que a pessoa pode fazer (ler, gravar, criar conectores, administrar).
2. **Privilégios (GRANT)**: sobre quais catálogos, schemas e tabelas o grupo pode agir.
3. **Filtro de linha**: quais linhas a pessoa vê (ex.: só a unidade dela).
4. **Máscara de coluna**: quais colunas aparecem escondidas (ex.: e-mail como `***`).

## Perfis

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

## Usuários

**Acessos → Usuários → Novo usuário**:

- **Usuário (login)**, nome, e-mail, **perfil**.
- **Senha**: deixe vazio para quem só entra por SSO.
- **Grupos**: de onde vêm os privilégios.
- **Atributos (JSON)**: informações usadas nos filtros de linha. Ex.: `{"unidade": "SP", "diretoria": "TI"}`.
- **Ativo**: desmarque para bloquear o acesso sem apagar o histórico.

Também nesta tela: **Desbloquear** (após tentativas erradas) e **Reiniciar MFA**.

## Grupos

**Acessos → Grupos**: nome, descrição, membros e, opcionalmente, o **Object ID do grupo no Entra ID**. Com o SSO ligado e o mapeamento configurado, quem entra pela Microsoft recebe os grupos automaticamente.

O grupo `admins` não pode ser removido.

## Privilégios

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

### Regra para ler uma tabela

O grupo precisa das **três** coisas:

```
USE_CATALOG no catálogo  +  USE_SCHEMA (no catálogo ou no schema)  +  SELECT (no catálogo, no schema ou na tabela)
```

Privilégios dados num nível valem para tudo abaixo. Por exemplo, `SELECT` no schema `seguranca.gold` vale para todas as tabelas do gold, inclusive as criadas depois.

**Donos** (o grupo dono do catálogo ou do schema) e **administradores** têm tudo, sem precisar de GRANT.

### Conceder pela tela

Selecione o catálogo, schema ou tabela no **Catálogo** → aba **Acessos** → escolha o grupo, marque os privilégios, opcionalmente uma **data de expiração**, e clique em **Conceder**. Para retirar, clique em **Revogar**.

### Conceder por SQL

```sql
GRANT USE_CATALOG, USE_SCHEMA ON CATALOG seguranca TO soc_sp;
GRANT SELECT ON SCHEMA seguranca.gold TO soc_sp;
GRANT MODIFY ON SCHEMA seguranca.bronze_tanium TO engenharia_dados;
REVOKE SELECT ON TABLE seguranca.gold.ativo_360 FROM soc_sp;
SHOW GRANTS ON SCHEMA seguranca.gold;
```

### Views

Uma view é lida com as permissões **de quem consulta**: a pessoa precisa de `SELECT` na view **e** nas tabelas que ela usa. Filtros e máscaras das tabelas de origem continuam valendo.

## Pedidos de acesso

Quem não tem acesso pode pedir pela aba Acessos da tabela. O pedido aparece em **Acessos → Pedidos de acesso** para quem gerencia o objeto, que clica em **Aprovar** ou **Negar**. Na aprovação, a plataforma concede também o `USE_CATALOG` e o `USE_SCHEMA` necessários. Tudo fica na auditoria.

## Filtros de linha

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

## Máscaras de coluna

**Acessos → Máscaras de coluna** define o que acontece com colunas marcadas com uma **tag** (a tag é colocada no Catálogo → Editar metadados):

| Tag | Expressão | Resultado |
| --- | --- | --- |
| `pii` | `'***'` | `***` |
| `confidencial` | `sha2(cast({col} as string), 256)` | um código: dá para contar e cruzar, não para ler |
| (exemplo) `parcial` | `concat(substr({col}, 1, 3), '***')` | `ana***` |

`{col}` representa a coluna original. Grupos isentos e administradores veem o valor real.

## Boas práticas

- Dê permissões a **grupos por função** (ex.: `soc_sp`, `gestores`, `engenharia_dados`), nunca a pessoas.
- Analistas costumam precisar só de `SELECT` no **gold**. O bronze fica com a engenharia.
- Use **expiração** para acessos temporários (auditorias, projetos).
- Faça uma revisão periódica: **Auditoria → Relatórios** mostra acessos negados e exportações.
