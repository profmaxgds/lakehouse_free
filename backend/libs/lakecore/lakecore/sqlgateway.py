"""Gateway SQL: toda consulta (editor SQL, notebooks, painéis) passa por aqui.

1. Interpreta o SQL (dialeto Spark) com sqlglot.
2. Resolve nomes catalogo.schema.tabela no catálogo da plataforma.
3. Confere perfil (o que a pessoa pode fazer) e privilégios (sobre o quê).
4. Reescreve as tabelas para o caminho Delta no ADLS aplicando filtro de linha e máscara de coluna.
5. Comandos de governança (CREATE CATALOG, GRANT, SHOW ...) são executados pela própria plataforma.

Ninguém lê um caminho do storage diretamente: referências do tipo delta.`abfss://...` são negadas
para quem não é administrador.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

import sqlglot
from sqlglot import exp
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog as cat_mod
from .config import get_settings
from .models import PRIVILEGES, Catalog, ExternalLocation, Grant, Group, MaskPolicy, RowFilter, Schema, Table
from .permissions import (PermissionDenied, Principal, can_manage, can_on_catalog, can_on_location, can_on_schema,
                          can_on_table, can_on_volume,
                          can_see_catalog, can_see_schema)

FILE_FORMATS = {"delta", "parquet", "csv", "json", "orc", "text", "binaryfile", "avro"}
ColumnsProvider = Callable[[Table], list[dict[str, Any]]]


class GatewayError(ValueError):
    pass


@dataclass
class Plan:
    kind: str  # spark | platform
    action: str  # read | write | ddl | governance | metadata | session
    statement: str | None = None  # SQL reescrito para o Spark
    tables: list[str] = field(default_factory=list)  # tabelas lógicas envolvidas
    target: Table | None = None  # tabela alvo de escrita/DDL
    refresh_target: bool = False
    columns: list[str] = field(default_factory=list)  # resultado de comandos da plataforma
    rows: list[list[Any]] = field(default_factory=list)
    message: str | None = None
    session: dict[str, str] = field(default_factory=dict)  # USE CATALOG / USE SCHEMA
    ctas_location: str | None = None  # CREATE TABLE ... AS SELECT: statement é o SELECT, gravado nesse caminho


# ----------------------------------------------------------------------------- utilidades
def _q(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple, set)):
        return "(" + ", ".join(_q(x) for x in v) + ")" if v else "(NULL)"
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def render_filter(expr: str, p: Principal) -> str:
    out = expr.replace("{user}", _q(p.username))
    for m in set(re.findall(r"\{attr:([a-zA-Z0-9_]+)\}", out)):
        out = out.replace("{attr:%s}" % m, _q(p.attributes.get(m)))
    return out


def _path_table(fmt: str, location: str, alias: str | None) -> exp.Table:
    t = exp.Table(this=exp.Identifier(this=location, quoted=True), db=exp.Identifier(this=fmt))
    if alias:
        t.set("alias", exp.TableAlias(this=exp.Identifier(this=alias, quoted=True)))
    return t


def _ident(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


class Gateway:
    def __init__(self, db: Session, principal: Principal, *, default_catalog: str | None = None,
                 default_schema: str | None = None, columns_provider: ColumnsProvider | None = None):
        self.db = db
        self.p = principal
        self.default_catalog = (default_catalog or "").lower() or None
        self.default_schema = (default_schema or "").lower() or None
        self.columns_provider = columns_provider
        self.fmt = get_settings().table_format

    # ------------------------------------------------------------------------- entrada
    def plan(self, sql: str) -> Plan:
        sql = sql.strip().rstrip(";").strip()
        if not sql:
            raise GatewayError("comando vazio")
        if ";" in _strip_strings(sql):
            raise GatewayError("execute um comando por vez")
        platform = self._platform_command(sql)
        if platform is not None:
            return platform
        try:
            tree = sqlglot.parse_one(sql, read="spark")
        except sqlglot.errors.ParseError as e:
            raise GatewayError(f"erro de sintaxe: {e.errors[0]['description'] if e.errors else e}") from e
        if isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)) or (
                isinstance(tree, exp.Subquery)):
            return self._read(tree)
        if isinstance(tree, exp.Insert):
            return self._insert(tree)
        if isinstance(tree, exp.Merge):
            return self._merge(tree)
        if isinstance(tree, (exp.Update, exp.Delete)):
            return self._update_delete(tree)
        if isinstance(tree, exp.Create):
            return self._create(tree)
        if isinstance(tree, exp.Drop):
            return self._drop(tree)
        if isinstance(tree, exp.Describe):
            return self._describe(tree)
        raise GatewayError("comando não suportado pelo gateway; fale com o administrador")

    # ------------------------------------------------------------------------- resolução
    def _cte_names(self, tree: exp.Expression) -> set[str]:
        return {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}

    def _resolve_parts(self, t: exp.Table) -> tuple[str, str, str]:
        catalog, db, name = (t.catalog or "").lower(), (t.db or "").lower(), (t.name or "").lower()
        if not db:
            if not (self.default_catalog and self.default_schema):
                raise GatewayError(f"tabela '{name}' sem catálogo e schema; use catalogo.schema.tabela ou USE")
            return self.default_catalog, self.default_schema, name
        if not catalog:
            if not self.default_catalog:
                raise GatewayError(f"tabela '{db}.{name}' sem catálogo; use catalogo.schema.tabela ou USE CATALOG")
            return self.default_catalog, db, name
        return catalog, db, name

    def _lookup(self, t: exp.Table) -> Table:
        if (t.db or "").lower() in FILE_FORMATS and not t.catalog:
            if not self.p.is_admin:
                raise PermissionDenied("acesso direto a arquivos do storage não é permitido; use o catálogo")
            raise GatewayError("caminho direto")  # tratado pelo chamador
        c, s, n = self._resolve_parts(t)
        tbl = cat_mod.get_table(self.db, c, s, n)
        if tbl is None:
            raise GatewayError(f"tabela ou view '{c}.{s}.{n}' não encontrada")
        return tbl

    def _is_direct_path(self, t: exp.Table) -> bool:
        return (t.db or "").lower() in FILE_FORMATS and not t.catalog

    # ------------------------------------------------------------------------- leitura
    def _rewrite_reads(self, tree: exp.Expression, used: list[str], depth: int = 0,
                       skip: set[int] | None = None) -> exp.Expression:
        if depth > 5:
            raise GatewayError("views aninhadas demais")
        ctes = self._cte_names(tree)
        skip = skip or set()
        for t in list(tree.find_all(exp.Table)):
            if id(t) in skip:
                continue
            if not t.db and t.name.lower() in ctes:
                continue
            if self._is_direct_path(t):
                if not self.p.is_admin:
                    raise PermissionDenied("acesso direto a arquivos do storage não é permitido; use o catálogo")
                continue
            tbl = self._lookup(t)
            if not can_on_table(self.db, self.p, tbl, "SELECT"):
                raise PermissionDenied(f"sem permissão SELECT em {tbl.full_name}")
            used.append(tbl.full_name)
            alias = t.alias_or_name
            if tbl.kind == "view":
                inner = sqlglot.parse_one(tbl.view_sql, read="spark")
                inner = self._rewrite_reads(inner, used, depth + 1)
                t.replace(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.Identifier(this=alias, quoted=True))))
                continue
            t.replace(self._secured_source(tbl, alias))
        return tree

    def _secured_source(self, tbl: Table, alias: str) -> exp.Expression:
        filters = self._row_filters(tbl)
        masks = self._masks(tbl)
        if not filters and not masks:
            return _path_table(tbl.format or self.fmt, tbl.location, alias)
        cols = tbl.columns or (self.columns_provider(tbl) if self.columns_provider else [])
        if masks and not cols:
            raise GatewayError(f"esquema de {tbl.full_name} desconhecido; atualize a tabela no catálogo")
        if cols:
            select_list = []
            for c in cols:
                name = c["name"]
                if name in masks:
                    select_list.append(f"{masks[name].replace('{col}', _ident(name))} AS {_ident(name)}")
                else:
                    select_list.append(_ident(name))
            proj = ", ".join(select_list)
        else:
            proj = "*"
        src = f"{tbl.format or self.fmt}.{_ident(tbl.location)}"
        where = (" WHERE " + " AND ".join(f"({f})" for f in filters)) if filters else ""
        sub = sqlglot.parse_one(f"SELECT {proj} FROM {src}{where}", read="spark")
        return exp.Subquery(this=sub, alias=exp.TableAlias(this=exp.Identifier(this=alias, quoted=True)))

    def _row_filters(self, tbl: Table) -> list[str]:
        if self.p.is_admin:
            return []
        out = []
        for rf in self.db.execute(select(RowFilter).where(RowFilter.table_id == tbl.id, RowFilter.enabled.is_(True))).scalars():
            if set(rf.exempt_group_ids or []) & self.p.group_ids:
                continue
            out.append(render_filter(rf.expression, self.p))
        return out

    def _masks(self, tbl: Table) -> dict[str, str]:
        if self.p.is_admin or not tbl.column_tags:
            return {}
        policies = {m.tag: m for m in self.db.execute(select(MaskPolicy).where(MaskPolicy.enabled.is_(True))).scalars()}
        out: dict[str, str] = {}
        for col, tags in (tbl.column_tags or {}).items():
            for tag in tags or []:
                pol = policies.get(tag)
                if pol and not (set(pol.exempt_group_ids or []) & self.p.group_ids):
                    out[col] = pol.mask_expression or "'***'"
                    break
        return out

    def _read(self, tree: exp.Expression) -> Plan:
        self._need("sql_read")
        used: list[str] = []
        tree = self._rewrite_reads(tree, used)
        return Plan(kind="spark", action="read", statement=tree.sql(dialect="spark"), tables=sorted(set(used)))

    # ------------------------------------------------------------------------- escrita
    def _target(self, t: exp.Table, priv: str = "MODIFY") -> Table:
        if self._is_direct_path(t):
            raise PermissionDenied("escrita direta em caminho do storage não é permitida")
        tbl = self._lookup(t)
        if tbl.kind == "view":
            raise GatewayError(f"{tbl.full_name} é uma view; não aceita escrita")
        if not can_on_table(self.db, self.p, tbl, priv):
            raise PermissionDenied(f"sem permissão {priv} em {tbl.full_name}")
        return tbl

    def _insert(self, tree: exp.Insert) -> Plan:
        self._need("sql_write")
        target_node = tree.this.this if isinstance(tree.this, exp.Schema) else tree.this
        tbl = self._target(target_node)
        used: list[str] = []
        if tree.expression is not None:
            self._rewrite_reads(tree.expression, used)
        target_node.replace(_path_table(tbl.format or self.fmt, tbl.location, None))
        return Plan(kind="spark", action="write", statement=tree.sql(dialect="spark"),
                    tables=sorted(set(used + [tbl.full_name])), target=tbl, refresh_target=True)

    def _merge(self, tree: exp.Merge) -> Plan:
        self._need("sql_write")
        target_node = tree.this
        tbl = self._target(target_node)
        alias = target_node.alias_or_name
        used: list[str] = []
        src = tree.args.get("using")
        if src is not None:
            if isinstance(src, exp.Table):
                wrapper = exp.Select().select("*").from_(src.copy())
                self._rewrite_reads(wrapper, used)
                new_src = wrapper.args["from"].this
                src.replace(new_src)
            else:
                self._rewrite_reads(src, used)
        target_node.replace(_path_table(tbl.format or self.fmt, tbl.location, alias))
        return Plan(kind="spark", action="write", statement=tree.sql(dialect="spark"),
                    tables=sorted(set(used + [tbl.full_name])), target=tbl, refresh_target=True)

    def _update_delete(self, tree: exp.Expression) -> Plan:
        self._need("sql_write")
        target_node = tree.this
        tbl = self._target(target_node)
        alias = target_node.alias_or_name
        used: list[str] = []
        skip = {id(target_node)}
        self._rewrite_reads(tree, used, skip=skip)
        target_node.replace(_path_table(tbl.format or self.fmt, tbl.location, alias if target_node.alias else None))
        return Plan(kind="spark", action="write", statement=tree.sql(dialect="spark"),
                    tables=sorted(set(used + [tbl.full_name])), target=tbl, refresh_target=True)

    # ------------------------------------------------------------------------- DDL
    def _create(self, tree: exp.Create) -> Plan:
        kind = (tree.args.get("kind") or "").upper()
        target_node = tree.this.this if isinstance(tree.this, exp.Schema) else tree.this
        if not isinstance(target_node, exp.Table):
            raise GatewayError("CREATE não suportado")
        if self._is_direct_path(target_node):
            raise PermissionDenied("criação direta em caminho do storage não é permitida")
        self._need("sql_ddl")
        c, s, n = self._resolve_parts(target_node)
        sch = cat_mod.get_schema(self.db, c, s)
        if sch is None:
            raise GatewayError(f"schema '{c}.{s}' não existe")
        if not can_on_schema(self.db, self.p, sch, "CREATE_TABLE"):
            raise PermissionDenied(f"sem permissão CREATE_TABLE em {c}.{s}")
        existing = cat_mod.get_table(self.db, c, s, n)
        if_not_exists = bool(tree.args.get("exists"))
        replace = bool(tree.args.get("replace"))

        if kind == "VIEW":
            body = tree.expression
            if body is None:
                raise GatewayError("CREATE VIEW precisa de AS SELECT")
            used: list[str] = []
            self._rewrite_reads(body.copy(), used)  # valida que quem cria enxerga as fontes
            if existing and not replace:
                if if_not_exists:
                    return Plan(kind="platform", action="ddl", message="view já existe")
                raise GatewayError(f"{c}.{s}.{n} já existe")
            view_sql = body.sql(dialect="spark")
            if existing:
                existing.view_sql, existing.kind = view_sql, "view"
                tbl = existing
            else:
                tbl = Table(schema_id=sch.id, name=cat_mod.norm_ident(n), kind="view", format="view",
                            view_sql=view_sql, created_by=self.p.username)
                self.db.add(tbl)
            self.db.flush()
            return Plan(kind="platform", action="ddl", tables=used, target=tbl, message=f"view {c}.{s}.{n} criada")

        if kind != "TABLE":
            raise GatewayError(f"CREATE {kind} não suportado")
        if existing and not replace:
            if if_not_exists:
                return Plan(kind="platform", action="ddl", message="tabela já existe")
            raise GatewayError(f"tabela {c}.{s}.{n} já existe")
        tbl = existing or cat_mod.ensure_table(self.db, c, s, n, created_by=self.p.username)
        used = []
        if tree.expression is not None:
            self._rewrite_reads(tree.expression, used)
            # CTAS: executa o SELECT e grava com o DataFrameWriter (funciona para Delta e Parquet)
            return Plan(kind="spark", action="ddl", statement=tree.expression.sql(dialect="spark"),
                        tables=sorted(set(used + [tbl.full_name])), target=tbl, refresh_target=True,
                        ctas_location=tbl.location)
        target_node.replace(_path_table(self.fmt, tbl.location, None))
        if tree.args.get("exists"):
            tree.set("exists", False)
        props = tree.args.get("properties")
        has_using = props is not None and any(isinstance(pp, exp.FileFormatProperty) for pp in props.expressions)
        stmt = tree.sql(dialect="spark")
        if not has_using:
            stmt = re.sub(r"^(CREATE\s+(OR\s+REPLACE\s+)?TABLE\s+\S+(\s*\(.*?\))?)",
                          lambda m: m.group(1) + f" USING {self.fmt.upper()}", stmt, count=1, flags=re.S | re.I)
        return Plan(kind="spark", action="ddl", statement=stmt, tables=sorted(set(used + [tbl.full_name])),
                    target=tbl, refresh_target=True)

    def _drop(self, tree: exp.Drop) -> Plan:
        kind = (tree.args.get("kind") or "").upper()
        if kind not in {"TABLE", "VIEW"}:
            raise GatewayError(f"DROP {kind} deve ser feito pela tela do catálogo")
        self._need("sql_ddl")
        target = tree.this or next(iter(tree.args.get("tables") or []), None)  # sqlglot ≥ 30 usa "tables"
        if not isinstance(target, exp.Table):
            raise GatewayError("informe a tabela: DROP TABLE catalogo.schema.tabela")
        try:
            tbl = self._lookup(target)
        except GatewayError:
            if tree.args.get("exists"):
                return Plan(kind="platform", action="ddl", message="nada a remover")
            raise
        if not can_on_table(self.db, self.p, tbl, "MANAGE"):
            raise PermissionDenied(f"sem permissão MANAGE em {tbl.full_name}")
        tbl.dropped = True
        self.db.flush()
        return Plan(kind="platform", action="ddl", target=tbl, tables=[tbl.full_name],
                    message=f"{tbl.full_name} removida do catálogo (dados preservados no storage para recuperação)")

    def _describe(self, tree: exp.Describe) -> Plan:
        self._need("sql_read")
        t = tree.this
        if not isinstance(t, exp.Table):
            raise GatewayError("DESCRIBE suporta apenas tabelas")
        tbl = self._lookup(t)
        if not can_on_table(self.db, self.p, tbl, "SELECT"):
            raise PermissionDenied(f"sem permissão SELECT em {tbl.full_name}")
        cols = tbl.columns or (self.columns_provider(tbl) if self.columns_provider and tbl.kind == "table" else [])
        tags = tbl.column_tags or {}
        return Plan(kind="platform", action="metadata", tables=[tbl.full_name], columns=["col_name", "data_type", "tags"],
                    rows=[[c["name"], c.get("type"), ", ".join(tags.get(c["name"], []))] for c in cols])

    # ------------------------------------------------------------------------- comandos da plataforma
    _RE = {
        "show_catalogs": re.compile(r"^SHOW\s+CATALOGS$", re.I),
        "show_schemas": re.compile(r"^SHOW\s+(SCHEMAS|DATABASES)(\s+(IN|FROM)\s+(?P<cat>\S+))?$", re.I),
        "show_tables": re.compile(r"^SHOW\s+TABLES(\s+(IN|FROM)\s+(?P<name>\S+))?$", re.I),
        "show_grants": re.compile(r"^SHOW\s+GRANTS\s+ON\s+(?P<type>CATALOG|SCHEMA|TABLE|VOLUME|EXTERNAL\s+LOCATION)\s+(?P<name>\S+)$", re.I),
        "create_volume": re.compile(r"^CREATE\s+VOLUME\s+(?P<ine>IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\w.]+)(\s+COMMENT\s+'(?P<comment>[^']*)')?$", re.I),
        "drop_volume": re.compile(r"^DROP\s+VOLUME\s+(?P<ie>IF\s+EXISTS\s+)?(?P<name>[`\w.]+)$", re.I),
        "show_volumes": re.compile(r"^SHOW\s+VOLUMES(\s+(IN|FROM)\s+(?P<name>\S+))?$", re.I),
        "create_location": re.compile(r"^CREATE\s+EXTERNAL\s+LOCATION\s+(?P<ine>IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\w]+)\s+URL\s+'(?P<url>[^']+)'(\s+COMMENT\s+'(?P<comment>[^']*)')?$", re.I),
        "show_locations": re.compile(r"^SHOW\s+EXTERNAL\s+LOCATIONS$", re.I),
        "create_catalog": re.compile(r"^CREATE\s+CATALOG\s+(?P<ine>IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\w]+)(\s+COMMENT\s+'(?P<comment>[^']*)')?$", re.I),
        "create_schema": re.compile(r"^CREATE\s+(SCHEMA|DATABASE)\s+(?P<ine>IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\w.]+)(\s+COMMENT\s+'(?P<comment>[^']*)')?$", re.I),
        "grant": re.compile(r"^(?P<op>GRANT|REVOKE)\s+(?P<privs>[\w\s,]+?)\s+ON\s+(?P<type>CATALOG|SCHEMA|TABLE|VOLUME|EXTERNAL\s+LOCATION)\s+(?P<name>[`\w.]+)\s+(TO|FROM)\s+(?P<group>`[^`]+`|\S+)$", re.I),
        "use": re.compile(r"^USE\s+(?P<what>CATALOG\s+|SCHEMA\s+)?(?P<name>[`\w.]+)$", re.I),
        "optimize": re.compile(r"^OPTIMIZE\s+(?P<name>[`\w.]+)(?P<rest>\s+(WHERE|ZORDER\s+BY).*)?$", re.I | re.S),
        "vacuum": re.compile(r"^VACUUM\s+(?P<name>[`\w.]+)(?P<rest>\s+RETAIN\s+\d+\s+HOURS)?$", re.I),
        "history": re.compile(r"^DESCRIBE\s+(?P<kind>HISTORY|DETAIL)\s+(?P<name>[`\w.]+)$", re.I),
        "restore": re.compile(r"^RESTORE\s+(TABLE\s+)?(?P<name>[`\w.]+)\s+TO\s+(?P<rest>(VERSION|TIMESTAMP)\s+AS\s+OF\s+.+)$", re.I),
    }

    def _platform_command(self, sql: str) -> Plan | None:
        flat = re.sub(r"\s+", " ", sql).strip()
        for key, rx in self._RE.items():
            m = rx.match(flat)
            if m:
                return getattr(self, f"_cmd_{key}")(m)
        return None

    def _split(self, name: str, levels: int) -> list[str]:
        parts = [x.strip("`").lower() for x in name.split(".")]
        if levels == 2 and len(parts) == 1 and self.default_catalog:
            parts = [self.default_catalog] + parts
        if levels == 3 and len(parts) == 2 and self.default_catalog:
            parts = [self.default_catalog] + parts
        if levels == 3 and len(parts) == 1 and self.default_catalog and self.default_schema:
            parts = [self.default_catalog, self.default_schema] + parts
        if len(parts) != levels:
            raise GatewayError(f"nome '{name}' incompleto: esperado {levels} partes")
        return parts

    def _table_from_name(self, name: str) -> Table:
        c, s, n = self._split(name, 3)
        tbl = cat_mod.get_table(self.db, c, s, n)
        if tbl is None:
            raise GatewayError(f"tabela '{c}.{s}.{n}' não encontrada")
        return tbl

    def _cmd_show_catalogs(self, m) -> Plan:
        cats = self.db.execute(select(Catalog).order_by(Catalog.name)).scalars()
        rows = [[c.name, c.comment] for c in cats if can_see_catalog(self.db, self.p, c)]
        return Plan(kind="platform", action="metadata", columns=["catalog", "comment"], rows=rows)

    def _cmd_show_schemas(self, m) -> Plan:
        cat_name = (m.group("cat") or self.default_catalog or "").strip("`").lower()
        cat = cat_mod.get_catalog(self.db, cat_name) if cat_name else None
        if cat is None:
            raise GatewayError("informe o catálogo: SHOW SCHEMAS IN <catalogo>")
        rows = [[cat.name, s.name, s.comment] for s in sorted(cat.schemas, key=lambda x: x.name)
                if can_see_schema(self.db, self.p, s)]
        return Plan(kind="platform", action="metadata", columns=["catalog", "schema", "comment"], rows=rows)

    def _cmd_show_tables(self, m) -> Plan:
        name = m.group("name") or (f"{self.default_catalog}.{self.default_schema}" if self.default_schema else "")
        if not name:
            raise GatewayError("informe o schema: SHOW TABLES IN <catalogo>.<schema>")
        c, s = self._split(name, 2)
        sch = cat_mod.get_schema(self.db, c, s)
        if sch is None:
            raise GatewayError(f"schema '{c}.{s}' não existe")
        rows = [[c, s, t.name, t.kind, t.comment] for t in sorted(sch.tables, key=lambda x: x.name)
                if not t.dropped and can_on_table(self.db, self.p, t, "SELECT")]
        return Plan(kind="platform", action="metadata", columns=["catalog", "schema", "table", "kind", "comment"], rows=rows)

    def _securable(self, typ: str, name: str):
        typ = re.sub(r"\s+", "_", typ.lower())
        if typ == "volume":
            c, s_, n = self._split(name, 3)
            obj = cat_mod.get_volume(self.db, c, s_, n)
            if obj is None:
                raise GatewayError(f"volume '{name}' não encontrado")
            return typ, obj
        if typ == "external_location":
            obj = self.db.execute(select(ExternalLocation).where(ExternalLocation.name == name.strip("`").lower())).scalar()
            if obj is None:
                raise GatewayError(f"local externo '{name}' não encontrado")
            return typ, obj
        if typ == "catalog":
            obj = cat_mod.get_catalog(self.db, name.strip("`"))
        elif typ == "schema":
            c, s = self._split(name, 2)
            obj = cat_mod.get_schema(self.db, c, s)
        else:
            obj = self._table_from_name(name)
        if obj is None:
            raise GatewayError(f"{typ} '{name}' não encontrado")
        return typ, obj

    def _cmd_show_grants(self, m) -> Plan:
        typ, obj = self._securable(m.group("type"), m.group("name"))
        if not (can_manage(self.db, self.p, typ, obj) or self.p.can("audit_read")):
            raise PermissionDenied("sem permissão para ver os acessos deste objeto")
        grants = self.db.execute(select(Grant).where(Grant.securable_type == typ, Grant.securable_id == obj.id)).scalars()
        rows = [[g.group.name, g.privilege, g.expires_at.isoformat() if g.expires_at else None, g.granted_by] for g in grants]
        return Plan(kind="platform", action="metadata", columns=["group", "privilege", "expires_at", "granted_by"], rows=rows)

    def _cmd_create_catalog(self, m) -> Plan:
        self._need("create_catalog")
        cat = cat_mod.create_catalog(self.db, m.group("name"), comment=m.group("comment"),
                                     created_by=self.p.username, if_not_exists=bool(m.group("ine")))
        return Plan(kind="platform", action="governance", message=f"catálogo {cat.name} pronto")

    def _cmd_create_schema(self, m) -> Plan:
        self._need("sql_ddl")
        c, s = self._split(m.group("name"), 2)
        cat = cat_mod.get_catalog(self.db, c)
        if cat is None:
            raise GatewayError(f"catálogo '{c}' não existe")
        if not can_on_catalog(self.db, self.p, cat, "CREATE_SCHEMA"):
            raise PermissionDenied(f"sem permissão CREATE_SCHEMA em {c}")
        sch = cat_mod.create_schema(self.db, c, s, comment=m.group("comment"), created_by=self.p.username,
                                    if_not_exists=bool(m.group("ine")))
        return Plan(kind="platform", action="governance", message=f"schema {c}.{sch.name} pronto")

    def _cmd_grant(self, m) -> Plan:
        op = m.group("op").upper()
        typ, obj = self._securable(m.group("type"), m.group("name"))
        if not can_manage(self.db, self.p, typ, obj):
            raise PermissionDenied("só administradores, donos ou quem tem MANAGE concede acesso")
        gname = m.group("group").strip("`")
        grp = self.db.execute(select(Group).where(Group.name == gname)).scalar()
        if grp is None:
            raise GatewayError(f"grupo '{gname}' não existe (permissões são sempre concedidas a grupos)")
        privs = [x.strip().upper().replace(" ", "_") for x in m.group("privs").split(",")]
        privs = ["ALL_PRIVILEGES" if x in {"ALL", "ALL_PRIVILEGES"} else x for x in privs]
        bad = [x for x in privs if x not in PRIVILEGES]
        if bad:
            raise GatewayError(f"privilégio inválido: {', '.join(bad)}. Válidos: {', '.join(PRIVILEGES)}")
        for pv in privs:
            existing = self.db.execute(select(Grant).where(Grant.group_id == grp.id, Grant.securable_type == typ,
                                                           Grant.securable_id == obj.id, Grant.privilege == pv)).scalar()
            if op == "GRANT" and existing is None:
                self.db.add(Grant(group_id=grp.id, securable_type=typ, securable_id=obj.id, privilege=pv,
                                  granted_by=self.p.username))
            elif op == "REVOKE" and existing is not None:
                self.db.delete(existing)
        self.db.flush()
        return Plan(kind="platform", action="governance",
                    message=f"{op} {', '.join(privs)} em {typ} {m.group('name')} para {gname}")

    def _cmd_create_volume(self, m) -> Plan:
        self._need("sql_ddl")
        c, s_, n = self._split(m.group("name"), 3)
        sch = cat_mod.get_schema(self.db, c, s_)
        if sch is None:
            raise GatewayError(f"schema '{c}.{s_}' não existe")
        if not (can_on_schema(self.db, self.p, sch, "CREATE_VOLUME") or can_on_schema(self.db, self.p, sch, "CREATE_TABLE")):
            raise PermissionDenied(f"sem permissão CREATE_VOLUME em {c}.{s_}")
        existing = cat_mod.get_volume(self.db, c, s_, n)
        if existing is not None:
            if m.group("ine"):
                return Plan(kind="platform", action="ddl", message="volume já existe")
            raise GatewayError(f"volume {c}.{s_}.{n} já existe")
        v = cat_mod.create_volume(self.db, c, s_, n, comment=m.group("comment"), created_by=self.p.username)
        return Plan(kind="platform", action="ddl", message=f"volume pronto: /Volumes/{c}/{s_}/{v.name}")

    def _cmd_drop_volume(self, m) -> Plan:
        self._need("sql_ddl")
        c, s_, n = self._split(m.group("name"), 3)
        v = cat_mod.get_volume(self.db, c, s_, n)
        if v is None:
            if m.group("ie"):
                return Plan(kind="platform", action="ddl", message="volume não existe")
            raise GatewayError(f"volume {c}.{s_}.{n} não existe")
        if not can_manage(self.db, self.p, "schema", v.schema):
            raise PermissionDenied("só o dono do schema (ou quem tem MANAGE) remove volumes")
        self.db.delete(v)
        self.db.flush()
        return Plan(kind="platform", action="ddl", message=f"volume {c}.{s_}.{n} removido do catálogo (os arquivos continuam no storage)")

    def _cmd_show_volumes(self, m) -> Plan:
        name = m.group("name") or (f"{self.default_catalog}.{self.default_schema}" if self.default_schema else None)
        if not name:
            raise GatewayError("use SHOW VOLUMES IN catalogo.schema")
        c, s_ = self._split(name, 2)
        sch = cat_mod.get_schema(self.db, c, s_)
        if sch is None:
            raise GatewayError(f"schema '{c}.{s_}' não existe")
        rows = [[v.name, f"/Volumes/{c}/{s_}/{v.name}", v.comment] for v in cat_mod.list_volumes(self.db, sch)
                if can_on_volume(self.db, self.p, v, "READ_VOLUME")]
        return Plan(kind="platform", action="metadata", columns=["volume", "caminho", "comentario"], rows=rows)

    def _cmd_create_location(self, m) -> Plan:
        if not self.p.is_admin:
            raise PermissionDenied("só administradores criam locais externos")
        name = m.group("name").strip("`").lower()
        if self.db.execute(select(ExternalLocation).where(ExternalLocation.name == name)).scalar():
            if m.group("ine"):
                return Plan(kind="platform", action="governance", message="local externo já existe")
            raise GatewayError(f"local externo {name} já existe")
        url = m.group("url").rstrip("/")
        if not (url.startswith("abfss://") or url.startswith("/")):
            raise GatewayError("URL do local externo: abfss://contêiner@conta.dfs.core.windows.net/pasta ou caminho local")
        self.db.add(ExternalLocation(name=name, url=url, comment=m.group("comment"), created_by=self.p.username))
        self.db.flush()
        return Plan(kind="platform", action="governance", message=f"local externo {name} → {url}")

    def _cmd_show_locations(self, m) -> Plan:
        rows = [[x.name, x.url, x.comment] for x in self.db.execute(select(ExternalLocation).order_by(ExternalLocation.name)).scalars()
                if can_on_location(self.db, self.p, x, "READ_FILES")]
        return Plan(kind="platform", action="metadata", columns=["nome", "url", "comentario"], rows=rows)

    def _cmd_use(self, m) -> Plan:
        what = (m.group("what") or "").strip().upper()
        parts = [x.strip("`").lower() for x in m.group("name").split(".")]
        if what == "CATALOG" or (not what and len(parts) == 1 and cat_mod.get_catalog(self.db, parts[0])):
            if cat_mod.get_catalog(self.db, parts[0]) is None:
                raise GatewayError(f"catálogo '{parts[0]}' não existe")
            return Plan(kind="platform", action="session", session={"catalog": parts[0]},
                        message=f"catálogo atual: {parts[0]}")
        if len(parts) == 2:
            c, s = parts
        elif self.default_catalog:
            c, s = self.default_catalog, parts[0]
        else:
            raise GatewayError("use USE CATALOG <c> antes, ou USE <catalogo>.<schema>")
        if cat_mod.get_schema(self.db, c, s) is None:
            raise GatewayError(f"schema '{c}.{s}' não existe")
        return Plan(kind="platform", action="session", session={"catalog": c, "schema": s},
                    message=f"schema atual: {c}.{s}")

    def _maintenance(self, m, verb: str) -> Plan:
        self._need("sql_ddl")
        tbl = self._table_from_name(m.group("name"))
        if not can_on_table(self.db, self.p, tbl, "MODIFY"):
            raise PermissionDenied(f"sem permissão MODIFY em {tbl.full_name}")
        rest = m.group("rest") or ""
        return Plan(kind="spark", action="ddl", statement=f"{verb} {self.fmt}.{_ident(tbl.location)}{rest}",
                    tables=[tbl.full_name], target=tbl)

    def _cmd_optimize(self, m) -> Plan:
        return self._maintenance(m, "OPTIMIZE")

    def _cmd_vacuum(self, m) -> Plan:
        return self._maintenance(m, "VACUUM")

    def _cmd_restore(self, m) -> Plan:
        self._need("sql_ddl")
        tbl = self._table_from_name(m.group("name"))
        if not can_on_table(self.db, self.p, tbl, "MANAGE"):
            raise PermissionDenied(f"sem permissão MANAGE em {tbl.full_name}")
        return Plan(kind="spark", action="ddl", target=tbl, tables=[tbl.full_name], refresh_target=True,
                    statement=f"RESTORE TABLE {self.fmt}.{_ident(tbl.location)} TO {m.group('rest')}")

    def _cmd_history(self, m) -> Plan:
        self._need("sql_read")
        tbl = self._table_from_name(m.group("name"))
        if not can_on_table(self.db, self.p, tbl, "SELECT"):
            raise PermissionDenied(f"sem permissão SELECT em {tbl.full_name}")
        return Plan(kind="spark", action="read", tables=[tbl.full_name],
                    statement=f"DESCRIBE {m.group('kind').upper()} {self.fmt}.{_ident(tbl.location)}")

    # -------------------------------------------------------------------------
    def _need(self, cap: str) -> None:
        if not self.p.can(cap):
            raise PermissionDenied(f"seu perfil ({self.p.profile}) não permite esta operação ({cap})")


def is_read_only(sql: str) -> bool:
    """True somente para SELECT/WITH/UNION (usado por painéis e alertas antes de executar)."""
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read="spark")
    except Exception:
        return False
    return isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery))


def _strip_strings(sql: str) -> str:
    """Remove literais e comentários para checar ';' fora deles."""
    sql = re.sub(r"'(?:[^'\\]|\\.)*'", "''", sql)
    sql = re.sub(r"`[^`]*`", "``", sql)
    sql = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
