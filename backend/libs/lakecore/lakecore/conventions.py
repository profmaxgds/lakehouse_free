"""Convenções de API inspiradas nas do Elasticsearch, usadas em toda a plataforma.

Referência: https://www.elastic.co/docs/reference/elasticsearch/rest-apis/api-conventions

- Date math (``now-1d/d``) nos parâmetros dos conectores, nas janelas de tempo e nos filtros.
- Unidades de tempo (``30s``, ``5m``, ``2h``, ``1d``) e de tamanho (``512mb``), em potências de 1024.
- Sintaxe multi-alvo: listas separadas por vírgula, curingas (``*``) e exclusão com ``-``. A exclusão só
  afeta o que veio antes dela: ``gold.*,-gold.tmp*`` exclui ``gold.tmp1``, mas ``gold.tmp*,-gold.tmp1,gold.*``
  inclui de novo. Nomes ocultos (que começam com ``_`` ou ``.``) só entram com curinga se pedidos.
- Cron no formato do Elastic (Quartz, 6 ou 7 campos, com segundos) além do cron de 5 campos.
- ``X-Opaque-Id`` (identifica o cliente) e ``traceparent`` (W3C trace context, um por requisição).
- Inteiros maiores que 2^53 viram texto no JSON enviado ao navegador (JavaScript perderia precisão).
"""
from __future__ import annotations

import calendar
import fnmatch
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Iterable

# ----------------------------------------------------------------------------- unidades
_TIME_UNITS = {"nanos": 1e-9, "micros": 1e-6, "ms": 1e-3, "s": 1, "m": 60, "h": 3600, "d": 86400}
_BYTE_UNITS = {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4, "pb": 1024 ** 5}


def parse_duration(value: str | int | float | None, default: float | None = None) -> float | None:
    """'30s' → 30.0; '5m' → 300.0; '500ms' → 0.5; número puro = segundos."""
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(nanos|micros|ms|s|m|h|d)?\s*", str(value))
    if not m:
        raise ValueError(f"duração inválida: {value!r} (use, por exemplo, 30s, 5m, 2h, 1d)")
    return float(m.group(1)) * _TIME_UNITS[m.group(2) or "s"]


def parse_bytes(value: str | int | None, default: int | None = None) -> int | None:
    """'512mb' → 536870912 (potências de 1024, como no Elastic)."""
    if value is None or value == "":
        return default
    if isinstance(value, int):
        return value
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(b|kb|mb|gb|tb|pb)?\s*", str(value).lower())
    if not m:
        raise ValueError(f"tamanho inválido: {value!r} (use, por exemplo, 512mb, 2gb)")
    return int(float(m.group(1)) * _BYTE_UNITS[m.group(2) or "b"])


# ----------------------------------------------------------------------------- date math
_DM_UNITS = {"y", "M", "w", "d", "h", "H", "m", "s"}


def _add(dt: datetime, n: int, unit: str) -> datetime:
    if unit == "y":
        return _add(dt, n * 12, "M")
    if unit == "M":
        month = dt.month - 1 + n
        year, month = dt.year + month // 12, month % 12 + 1
        day = min(dt.day, calendar.monthrange(year, month)[1])
        return dt.replace(year=year, month=month, day=day)
    seconds = {"w": 604800, "d": 86400, "h": 3600, "H": 3600, "m": 60, "s": 1}[unit]
    return dt + timedelta(seconds=n * seconds)


def _round(dt: datetime, unit: str) -> datetime:
    if unit == "y":
        return dt.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    if unit == "M":
        return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if unit == "w":
        d = dt - timedelta(days=dt.weekday())
        return d.replace(hour=0, minute=0, second=0, microsecond=0)
    if unit == "d":
        return dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if unit in ("h", "H"):
        return dt.replace(minute=0, second=0, microsecond=0)
    if unit == "m":
        return dt.replace(second=0, microsecond=0)
    return dt.replace(microsecond=0)


def date_math(expr: str, now: datetime | None = None) -> datetime:
    """Avalia date math do Elastic: 'now', 'now-1d', 'now-1M/M', 'now/d+8h', '2026-01-01||+1M/d'."""
    now = now or datetime.now(timezone.utc)
    expr = expr.strip()
    if expr.startswith("now"):
        base, rest = now, expr[3:]
    elif "||" in expr:
        anchor, rest = expr.split("||", 1)
        base = parse_datetime(anchor)
    else:
        return parse_datetime(expr)
    dt = base
    for m in re.finditer(r"([+-]\d+|/)([yMwdhHms])", rest):
        op, unit = m.group(1), m.group(2)
        dt = _round(dt, unit) if op == "/" else _add(dt, int(op), unit)
    leftover = re.sub(r"([+-]\d+|/)([yMwdhHms])", "", rest)
    if leftover.strip():
        raise ValueError(f"date math inválida: {expr!r}")
    return dt


def parse_datetime(value: str) -> datetime:
    v = value.strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{10}", v):
        return datetime.fromtimestamp(int(v), timezone.utc)
    if re.fullmatch(r"\d{13}", v):
        return datetime.fromtimestamp(int(v) / 1000, timezone.utc)
    dt = datetime.fromisoformat(v)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_JAVA_FMT = [("yyyy", "%Y"), ("MM", "%m"), ("dd", "%d"), ("HH", "%H"), ("hh", "%I"), ("mm", "%M"), ("ss", "%S"),
             ("SSS", "{ms}"), ("XXX", "{tz}"), ("Z", "{tzc}"), ("a", "%p")]


def format_datetime(dt: datetime, fmt: str | None = None) -> str:
    """Formatos: padrão ISO 8601 em UTC com 'Z'; 'epoch_second', 'epoch_millis'; ou padrão Java do Elastic
    ('yyyy-MM-dd', "yyyy-MM-dd'T'HH:mm:ss.SSSXXX"). Atenção: 'mm' é minuto e 'MM' é mês, como no Elastic."""
    dt = dt.astimezone(timezone.utc)
    if not fmt or fmt == "iso":
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if fmt == "epoch_second":
        return str(int(dt.timestamp()))
    if fmt == "epoch_millis":
        return str(int(dt.timestamp() * 1000))
    out, i = [], 0
    while i < len(fmt):
        if fmt[i] == "'":
            j = fmt.index("'", i + 1)
            out.append(fmt[i + 1:j]); i = j + 1
            continue
        for java, py in _JAVA_FMT:
            if fmt.startswith(java, i):
                if py == "{ms}":
                    out.append(f"{dt.microsecond // 1000:03d}")
                elif py == "{tz}":
                    out.append("Z")
                elif py == "{tzc}":
                    out.append("+0000")
                else:
                    out.append(dt.strftime(py))
                i += len(java)
                break
        else:
            out.append(fmt[i]); i += 1
    return "".join(out)


_TPL = re.compile(r"\{\{\s*([^}|]+?)\s*(?:\|\s*([^}]+?)\s*)?\}\}")


def render(value, watermark: str | None = None, now: datetime | None = None, extra: dict | None = None):
    """Aplica os marcadores em textos, dicionários e listas:
    {watermark} → última marca d'água; {{now-1d/d}} ou {{now-1d/d|yyyy-MM-dd}} → date math formatada;
    {{watermark|epoch_second}} → marca d'água convertida; {nome} → valores de `extra`."""
    if isinstance(value, dict):
        return {k: render(v, watermark, now, extra) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, watermark, now, extra) for v in value]
    if not isinstance(value, str):
        return value

    def repl(m: re.Match) -> str:
        expr, fmt = m.group(1), m.group(2)
        if expr == "watermark":
            if watermark is None:
                return ""
            return format_datetime(parse_datetime(watermark), fmt) if fmt else str(watermark)
        return format_datetime(date_math(expr, now), fmt)

    whole = _TPL.fullmatch(value.strip())
    out = _TPL.sub(repl, value)
    if whole and (whole.group(2) or "").startswith("epoch_") and out.isdigit():
        return int(out)  # corpo JSON recebe número (ex.: filtros "since" do Tenable)
    if watermark is not None:
        out = out.replace("{watermark}", str(watermark))
    for k, v in (extra or {}).items():
        out = out.replace("{" + k + "}", str(v))
    return out


# ----------------------------------------------------------------------------- multi-alvo
def multi_target(names: Iterable[str], expr: str | None, *, include_hidden: bool = False) -> list[str]:
    """Filtra `names` com a sintaxe multi-alvo do Elastic (vírgulas, curingas e exclusões com '-')."""
    names = list(names)
    if expr is None or expr.strip() in ("", "*", "_all"):
        return [n for n in names if include_hidden or not _hidden(n)]
    selected: list[str] = []
    for raw in expr.split(","):
        part = raw.strip()
        if not part:
            continue
        if part == "-":
            raise ValueError("'-' sozinho não é um alvo válido")
        if part.startswith("-") and selected is not None:
            pat = part[1:]
            selected = [n for n in selected if not fnmatch.fnmatchcase(n, pat)]
            continue
        if any(c in part for c in "*?"):
            hits = [n for n in names if fnmatch.fnmatchcase(n, part)
                    and (include_hidden or not _hidden(n) or _hidden(part))]
        else:
            hits = [n for n in names if n == part]
        selected += [h for h in hits if h not in selected]
    return selected


def _hidden(name: str) -> bool:
    return name.split(".")[-1].startswith(("_", "."))


# ----------------------------------------------------------------------------- cron
_DOW = {"SUN": "0", "MON": "1", "TUE": "2", "WED": "3", "THU": "4", "FRI": "5", "SAT": "6"}


def normalize_cron(expr: str) -> str:
    """Aceita cron de 5 campos ou o formato do Elastic/Quartz (segundos, minuto, hora, dia, mês, dia da semana
    [ano]) e devolve 5 campos. Ex.: '0 5 9 ? * MON-FRI' → '5 9 * * 1-5'."""
    parts = expr.split()
    if len(parts) == 5:
        return expr.strip()
    if len(parts) not in (6, 7):
        raise ValueError("cron inválido: use 5 campos (min hora dia mês semana) ou 6/7 no formato do Elastic")
    sec, minute, hour, dom, mon, dow = parts[:6]
    if len(parts) == 7 and parts[6] not in ("*", "?"):
        raise ValueError("o campo de ano do cron Quartz não é suportado")
    if sec not in ("0", "*"):
        raise ValueError("a menor resolução das agendas é 1 minuto: use 0 no campo de segundos")
    if "W" in dom:
        raise ValueError("o caractere W (dia útil mais próximo) não é suportado")
    dom = "*" if dom == "?" else dom
    dow = "*" if dow == "?" else dow
    for k, v in _DOW.items():
        dow = dow.replace(k, v)
    # Quartz numera domingo=1…sábado=7; cron comum usa 0…6
    def conv(tok: str) -> str:
        if tok.isdigit():
            return str((int(tok) - 1) % 7)
        return tok
    if any(ch.isdigit() for ch in dow) and not any(k in parts[5] for k in _DOW):
        dow = re.sub(r"(?<![#\d])\d+", lambda m: conv(m.group(0)), dow)
    return f"{minute} {hour} {dom} {mon} {dow}"


# ----------------------------------------------------------------------------- rastreio
def new_traceparent() -> str:
    """W3C trace context: versão-traceid-spanid-flags. Um por requisição."""
    return f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"


def trace_id(traceparent: str | None) -> str | None:
    m = re.fullmatch(r"[0-9a-f]{2}-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}", (traceparent or "").strip().lower())
    return m.group(1) if m and m.group(1) != "0" * 32 else None


_JS_SAFE = 2 ** 53 - 1


def js_safe_int(v):
    """Inteiros fora do intervalo seguro do JavaScript vão como texto (ex.: IDs de 64 bits)."""
    if isinstance(v, int) and not isinstance(v, bool) and abs(v) > _JS_SAFE:
        return str(v)
    return v
