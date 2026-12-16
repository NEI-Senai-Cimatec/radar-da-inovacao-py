"""Normalização textual, parser booleano com AST, filtros estruturados e trimming para IA."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from app.config import env_int

_WS_RE = re.compile(r"\s+")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BOOL_TOKEN_RE = re.compile(r'"[^"]+"|\(|\)|\bAND\b|\bOR\b|\bNOT\b|[^\s()]+', re.IGNORECASE)
_SPACE_RE = re.compile(r"\s")


def sanitize_utf8_text(value: Any) -> str:
    """Remove caracteres de controle mantendo quebras de linha e UTF-8 válido."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return _CTRL_RE.sub("", value)


def normalize_ws(value: Any) -> str:
    return _WS_RE.sub(" ", sanitize_utf8_text(value)).strip()


def normalize_lines_ws(value: Any) -> str:
    txt = sanitize_utf8_text(value).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_WS_RE.sub(" ", ln).strip() for ln in txt.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def normalize_text(value: Any) -> str:
    """Converte texto para minúsculas ASCII sem acentuação e com espaços colapsados."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    if not value:
        return ""
    if value.isascii():
        return " ".join(value.lower().split())
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(ascii_only.lower().split())


def make_hash(*parts: Any) -> str:
    raw = "||".join("" if p is None else str(p) for p in parts)
    return hashlib.md5(raw.encode("utf-8", errors="ignore")).hexdigest()


def safe_split(value: Any, sep_pattern: str = r"[;\n,|]+") -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple, set)) else [value]
    out: list[str] = []
    seen: set[str] = set()
    rx = re.compile(sep_pattern)
    for item in items:
        if item is None:
            continue
        for tok in rx.split(str(item)):
            tok_clean = tok.strip()
            if tok_clean and tok_clean not in seen:
                seen.add(tok_clean)
                out.append(tok_clean)
    return out


DEFAULT_SEARCH_COLS = (
    "titulo",
    "subtitulo",
    "descricao_resumida",
    "descricao_completa",
    "palavras_chave",
    "area_tematica",
    "elegibilidade",
)


def build_row_search_text(row: dict[str, Any], text_cols: Sequence[str] = DEFAULT_SEARCH_COLS) -> str:
    if (
        isinstance(row.get("_search_text"), str)
        and tuple(text_cols) == DEFAULT_SEARCH_COLS
    ):
        return row["_search_text"]
    combined = " ".join(str(row.get(col) or "") for col in text_cols if col in row)
    return normalize_text(combined)


def insert_implicit_and(tokens: list[str]) -> list[str]:
    if len(tokens) <= 1:
        return tokens
    ops = {"AND", "OR", "NOT", "(", ")"}
    out: list[str] = []
    for i, cur in enumerate(tokens):
        out.append(cur)
        if i == len(tokens) - 1:
            break
        nxt = tokens[i + 1]
        cur_is_term = cur not in ops
        nxt_is_term = nxt not in ops
        if (cur_is_term or cur == ")") and (nxt_is_term or nxt in {"(", "NOT"}):
            out.append("AND")
    return out


def tokenize_boolean_query(query: str | None) -> list[str]:
    q = normalize_ws(query or "")
    if not q:
        return []
    raw = _BOOL_TOKEN_RE.findall(q)
    if not raw:
        return []
    normalized = [tok.upper() if tok.upper() in {"AND", "OR", "NOT"} else tok for tok in raw]
    return insert_implicit_and(normalized)


def term_to_regex(term: str) -> re.Pattern[str]:
    t = term or ""
    is_phrase = len(t) >= 2 and t.startswith('"') and t.endswith('"')
    raw = t[1:-1] if is_phrase else t
    raw = normalize_text(raw)
    if not raw:
        return re.compile(r"(?!)")
    body = ".*".join(re.escape(part) for part in raw.split("*"))
    if is_phrase or _SPACE_RE.search(raw):
        return re.compile(body, re.IGNORECASE)
    return re.compile(rf"\b{body}\b", re.IGNORECASE)


@dataclass
class BooleanNode:
    kind: str  # TERM | AND | OR | NOT
    value: str | None = None
    pattern: re.Pattern[str] | None = None
    children: tuple[BooleanNode, ...] = ()


def parse_boolean_query(query: str | None) -> BooleanNode | None:
    tokens = tokenize_boolean_query(query)
    if not tokens:
        return None
    if not any(t in {"AND", "OR", "NOT", "(", ")"} for t in tokens):
        return BooleanNode(
            kind="OR",
            children=tuple(
                BooleanNode(kind="TERM", value=t, pattern=term_to_regex(t))
                for t in tokens
            ),
        )

    pos = 0

    def cur() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def consume(expected: str | None = None) -> str:
        nonlocal pos
        tok = cur()
        if expected is not None and tok != expected:
            raise ValueError(f"Token inesperado: esperado '{expected}', recebido '{tok}'")
        if tok is None:
            raise ValueError("Consulta booleana incompleta.")
        pos += 1
        return tok

    def parse_expression() -> BooleanNode:
        node = parse_term()
        children = [node]
        while cur() == "OR":
            consume("OR")
            children.append(parse_term())
        return children[0] if len(children) == 1 else BooleanNode(kind="OR", children=tuple(children))

    def parse_term() -> BooleanNode:
        node = parse_factor()
        children = [node]
        while cur() == "AND":
            consume("AND")
            children.append(parse_factor())
        return children[0] if len(children) == 1 else BooleanNode(kind="AND", children=tuple(children))

    def parse_factor() -> BooleanNode:
        if cur() == "NOT":
            consume("NOT")
            return BooleanNode(kind="NOT", children=(parse_factor(),))
        return parse_primary()

    def parse_primary() -> BooleanNode:
        tok = cur()
        if tok == "(":
            consume("(")
            inner = parse_expression()
            consume(")")
            return inner
        if tok is None:
            raise ValueError("Consulta booleana incompleta.")
        consume()
        return BooleanNode(kind="TERM", value=tok, pattern=term_to_regex(tok))

    ast = parse_expression()
    if pos < len(tokens):
        raise ValueError("Consulta booleana inválida: tokens remanescentes.")
    return ast


def evaluate_boolean_ast(ast: BooleanNode | None, norm_text: str) -> bool:
    if ast is None:
        return True
    if ast.kind == "TERM":
        return bool(ast.pattern and ast.pattern.search(norm_text))
    if ast.kind == "AND":
        return all(evaluate_boolean_ast(ch, norm_text) for ch in ast.children)
    if ast.kind == "OR":
        return any(evaluate_boolean_ast(ch, norm_text) for ch in ast.children)
    if ast.kind == "NOT":
        return not evaluate_boolean_ast(ast.children[0], norm_text)
    return True


def extract_terms_from_ast(ast: BooleanNode | None, positive_only: bool = True) -> list[str]:
    if ast is None:
        return []
    if ast.kind == "TERM":
        val = (ast.value or "").strip('"')
        return [val] if val else []
    if ast.kind == "NOT":
        if positive_only:
            return []
        return extract_terms_from_ast(ast.children[0], positive_only=False)
    out: list[str] = []
    seen: set[str] = set()
    for ch in ast.children:
        for term in extract_terms_from_ast(ch, positive_only=positive_only):
            if term not in seen:
                seen.add(term)
                out.append(term)
    return out


def extract_query_terms(query: str | None) -> list[str]:
    try:
        ast = parse_boolean_query(query)
    except ValueError:
        return []
    return extract_terms_from_ast(ast, positive_only=True)


def apply_boolean_search(
    rows: list[dict[str, Any]],
    query: str | None,
    text_cols: Sequence[str] = DEFAULT_SEARCH_COLS,
) -> list[dict[str, Any]]:
    q = normalize_ws(query or "")
    if not q:
        return [{**r, "matched_terms": ""} for r in rows]

    ast = parse_boolean_query(q)
    pos_terms = []
    seen_pos: set[str] = set()
    for term in extract_terms_from_ast(ast, positive_only=True):
        nt = normalize_text(term)
        if nt and nt not in seen_pos:
            seen_pos.add(nt)
            pos_terms.append((nt, term_to_regex(nt)))

    out: list[dict[str, Any]] = []
    for row in rows:
        txt = build_row_search_text(row, text_cols=text_cols)
        if evaluate_boolean_ast(ast, txt):
            hits = [nt for nt, pat in pos_terms if pat.search(txt)]
            out.append({**row, "matched_terms": "; ".join(hits)})
    return out


def build_advanced_query(
    required_terms: str = "",
    optional_terms: str = "",
    exclude_terms: str = "",
    exact_phrase: str = "",
) -> str:
    req = safe_split(required_terms)
    opt = safe_split(optional_terms)
    exc = safe_split(exclude_terms)
    exa = safe_split(exact_phrase)
    chunks: list[str] = []
    if req:
        chunks.append(" AND ".join(req))
    if opt:
        chunks.append(f"({' OR '.join(opt)})")
    if exa:
        chunks.append(" AND ".join(f'"{x}"' for x in exa))
    if exc:
        chunks.append(" AND ".join(f"NOT {x}" for x in exc))
    return normalize_ws(" AND ".join(chunks))


def trim_for_ai(
    text: str | None,
    max_chars: int | None = None,
    window: int = 120,
    header_chars: int = 4000,
    tail_chars: int = 2000,
) -> str:
    limit = max_chars if (max_chars and max_chars > 0) else env_int("AI_MAX_CHARS", 12000)
    txt = normalize_ws(text or "")
    if len(txt) <= limit:
        return txt

    keywords = ("prazo", "deadline", "submiss", "inscri", "valor", "orçamento", "orcamento", "budget", "recurso")
    windows: list[str] = []
    for kw in keywords:
        for m in re.finditer(re.escape(kw), txt, re.IGNORECASE):
            st = max(0, m.start() - window)
            en = min(len(txt), m.end() + window)
            windows.append(txt[st:en])

    header = txt[:header_chars]
    tail = txt[max(0, len(txt) - tail_chars):]
    combined = "\n\n---\n\n".join([header, *windows, tail])
    return combined[:limit]
