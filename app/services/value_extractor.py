"""Extrator estrito de valores monetários explícitos em textos de editais (sem estimativas)."""
from __future__ import annotations

import re
from typing import Any

from app.domain.text_search import normalize_text

_CURRENCY_RE = re.compile(
    r"(?:"
    r"(?P<cur>R\$|US\$|U\$|CAD|EUR|USD|GBP|€|£|\$)\s*"
    r"(?P<num>\d[\d.,]*)"
    r"(?:\s*(?:-|a|até|to)\s*(?:R\$|US\$|U\$|€|£|\$)?\s*\d[\d.,]*)?"
    r"\s*(?P<mult>bilh(?:ão|ões|oes)|milh(?:ão|ões|oes)|billion|million|thousand|\bmil\b|[MBK](?![a-zA-Z]))?"
    r"|"
    r"(?P<num2>\d[\d.,]*)\s*(?:(?P<mult2>bilh(?:ão|ões|oes)|milh(?:ão|ões|oes)|billion|million|thousand|\bmil\b)\s+)?(?P<cur2>EUR|USD|BRL|GBP|reais|euros|d[oó]lares)"
    r")",
    re.IGNORECASE,
)

_POS_CTX_RE = re.compile(
    r"(?:valor\s+global|valor\s+total|valor\s+do\s+edital|valor\s+(?:de\s+)?premia[çc][ãa]o|valor\s+m[aá]ximo|"
    r"valor\s+dispon[íi]vel|recurso\s+global|limite\s+de\s+financiamento|"
    r"premia[çc][ãa]o|pr[êe]mio|recursos\s+(?:de|no\s+valor|totais|dispon[íi]veis|alocados|oriundos|n[aã]o\s+reembols[aá]veis)|"
    r"investimento|financiamento|fomento|subven[çc][ãa]o|aporte|montante|or[çc]amento|dota[çc][ãa]o|"
    r"teto|aux[íi]lio|bolsa|apoio\s+financeiro|contemplad[oa]s|global\s+de|"
    r"expected\s+project\s+funding|estimated\s+total\s+program\s+funding|total\s+estimated\s+funding|estimated\s+funding|"
    r"disponibilizar[aá](?:\s+inicialmente)?|previstos?(?:\s+nesta\s+chamada)?|limitad[oa]s?\s+a|teto\s+de|"
    r"anticipated\s+funding(?:\s+amount)?|program\s+budget|funding\s+ceiling|contract\s+ceiling|funding\s+available|"
    r"award\s+ceiling|award\s+amount|maximum\s+(?:eu\s+|esa\s+)?contribution|contribution\s+per\s+project|indicative\s+budget|"
    r"maximum\s+(?:award|funding)|total\s+funding|program\s+funding|total\s+budget|limited\s+to|prize|fellowship|stipend|scholarship|"
    r"monthly\s+(?:fellowship|allowance|stipend)|grant\s+of|amount\s+(?:is|of|to)|funding\s+per|"
    r"activity\s+cost|eligible\s+cost|co-?funding|supplemental\s+funding|funding\s+of|budget\s+of|available\s+funding|worth|up\s+to)",
    re.IGNORECASE,
)

_NEG_CTX_RE = re.compile(
    r"(?:head\s+of\s+each\s+agency|agency\s+with|executive\s+order|memorandum|"
    r"if\s+the\s+budget\s+exceeds|exceeds\s+[\$€£]|taxa\s+de\s+inscri[çc][ãa]o|"
    r"inscri[çc][ãa]o\s+no\s+valor|faturamento|receita\s+(?:bruta|operacional)|capital\s+social|"
    r"patrim[ôo]nio\s+l[íi]quido|annual\s+revenue|turnover|multa\s+de|penalty\s+of|"
    r"porte\s+da\s+empresa|m[ée]dia\s+empresa\s+i+|strategic\s+plan|annual\s+budget\s+of\s+about|"
    r"perda(?:s)?|preju[ií]zo(?:s)?|dano(?:s)?|indeniza[çc][ãa]o|impacto\s+econ[oô]mico|"
    r"custo\s+(?:de|dos|das|estimado|anual|social|global)|despesa(?:s)?|\bpib\b|\bgdp\b|"
    r"tamanho\s+de\s+mercado|market\s+size|economic\s+loss(?:es)?|estimated\s+loss(?:es)?|"
    r"annual\s+loss(?:es)?|loss(?:es)?\s+of|damage(?:s)?\s+of|cost\s+of|costs\s+of|"
    r"disaster\s+loss|climate\s+loss|insurance\s+claim|san[çc][ãa]o)",
    re.IGNORECASE,
)

# Teto de sanidade para um único edital/chamada (evita valores macroeconômicos de trilhões/centenas de bilhões)
_MAX_GRANT_VALUE = 20_000_000_000.0


def _norm_currency(cur_tok: str, default_currency: str = "BRL") -> str:
    c = cur_tok.strip().upper()
    if c == "R$":
        return "BRL"
    if c in {"US$", "U$", "USD"}:
        return "USD"
    if c in {"€", "EUR"}:
        return "EUR"
    if c in {"£", "GBP"}:
        return "GBP"
    if c == "CAD":
        return "CAD"
    if c == "$":
        return default_currency if default_currency in {"USD", "CAD"} else "USD"
    return default_currency


def _parse_num_token(num_s: str, moeda: str) -> float | None:
    s = num_s.strip().rstrip(".,;:")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[-1]) <= 2:
            s = s.replace(",", ".")
        elif len(parts) >= 2 and all(len(p) == 3 for p in parts[1:]):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[-1]) == 3):
            s = s.replace(".", "")
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None


def _multiplier(mult_tok: str | None) -> float:
    if not mult_tok:
        return 1.0
    m = normalize_text(mult_tok)
    if m.startswith(("bilh", "billion")) or m == "b":
        return 1_000_000_000.0
    if m.startswith(("milh", "million")) or m == "m":
        return 1_000_000.0
    if m in {"mil", "thousand", "k"}:
        return 1_000.0
    return 1.0


def extract_explicit_funding_value(row: dict[str, Any]) -> tuple[float, str, str] | None:
    """Extrai (valor, moeda, trecho_evidencia) apenas quando explicitamente descrito no edital."""
    existing_fin = row.get("valor_financiado")
    existing_teto = row.get("valor_teto_projeto")
    if isinstance(existing_fin, (int, float)) and existing_fin > 0:
        return None
    if isinstance(existing_teto, (int, float)) and existing_teto > 0:
        return None

    pais = normalize_text(row.get("pais_origem") or "")
    if any(k in pais for k in ("estados unidos", "united states", "eua", "usa")):
        default_cur = "USD"
    elif any(k in pais for k in ("europa", "alemanha", "franca", "espanha", "portugal", "uniao europeia")):
        default_cur = "EUR"
    else:
        default_cur = "BRL"
    db_moeda = str(row.get("moeda") or "").strip().upper()
    if db_moeda in {"BRL", "USD", "EUR", "GBP"} or (db_moeda == "CAD" and "canada" in pais):
        default_cur = db_moeda

    fields = (
        ("titulo", str(row.get("titulo") or "")),
        ("descricao_resumida", str(row.get("descricao_resumida") or "")),
        ("descricao_completa", str(row.get("descricao_completa") or "")),
        ("texto_bruto", str(row.get("texto_bruto") or "")),
    )

    candidates: list[tuple[int, float, str, str]] = []
    for f_idx, (_fname, text) in enumerate(fields):
        if not text:
            continue
        for m in _CURRENCY_RE.finditer(text):
            raw_cur = m.group("cur") or m.group("cur2") or ""
            raw_num = m.group("num") or m.group("num2") or ""
            raw_mult = m.group("mult") or m.group("mult2")
            if raw_cur.lower().startswith("reai"):
                raw_cur = "BRL"
            elif raw_cur.lower().startswith("euro"):
                raw_cur = "EUR"
            elif raw_cur.lower().startswith("d"):
                raw_cur = "USD"
            cur = _norm_currency(raw_cur, default_currency=default_cur)
            base_num = _parse_num_token(raw_num, cur)
            if base_num is None:
                continue
            mult = _multiplier(raw_mult)
            if mult == 1_000.0 and base_num >= 10_000:
                mult = 1.0
            val = round(base_num * mult, 2)
            # Evita números minúsculos sem multiplicador ou valores macroeconômicos irreais
            if val < 500 or val >= _MAX_GRANT_VALUE:
                continue
            start = max(0, m.start() - 180)
            end = min(len(text), m.end() + 100)
            ctx = re.sub(r"\s+", " ", text[start:end]).strip()
            if _NEG_CTX_RE.search(ctx):
                continue
            has_pos = bool(_POS_CTX_RE.search(ctx))
            # Em descricao_completa e texto_bruto, exige contexto financeiro explícito de fomento
            if _fname in {"descricao_completa", "texto_bruto"} and not has_pos:
                continue
            # Prioridade: contexto positivo > campo mais nobre > maior valor explícito
            score = (100 if has_pos else 0) + (30 - f_idx * 8)
            candidates.append((score, val, cur, ctx[:180]))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    _, best_val, best_cur, snippet = candidates[0]
    return best_val, best_cur, snippet
