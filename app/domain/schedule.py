"""Parser oficial de cronogramas, retificações e extração estrita de prazos."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import STATUS_TZ_NAME
from app.domain.text_search import normalize_text, sanitize_utf8_text

SCHEDULE_STAGES = (
    "submissao_inicio",
    "submissao_fim",
    "avaliacao",
    "resultado_preliminar",
    "recurso",
    "resultado_final",
    "implementacao",
    "outro",
)

MONTHS_ALL = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "feb": 2, "apr": 4, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_RE_DMY_TOKEN = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})$")
_RE_ISO_TOKEN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_RE_PT_TOKEN = re.compile(r"^(\d{1,2})(?:o|\.)?\s+de\s+([a-z]+)\s+de\s+(\d{4})$")

_RE_STAGE_RES_FINAL = re.compile(r"resultado final|resultado definitivo|divulgacao do resultado|homologacao|final result")
_RE_STAGE_RES_PRELIM = re.compile(r"resultado (inicial|preliminar|parcial|provisorio)|classificatorio|preliminary result")
_RE_STAGE_RECURSO = re.compile(r"recurso|recursal|interposicao|appeal")
_RE_STAGE_IMPL = re.compile(r"implementacao|assinatura|outorga|vigencia|inicio das atividades|inicio do projeto|grant agreement")
_RE_STAGE_AVAL = re.compile(r"avaliacao|julgamento|analise|selecao dos|evaluation|review")
_RE_STAGE_INI = re.compile(
    r"(inicio|abertura|a partir de|opening date|opens|application opens|call opens|released).*(recebimento|inscri|proposta|submissao|envio|candidatura|proposal|application)"
    r"|(recebimento|inscri\w*|submissao|envio|proposal|application).*(inicio|abertura|open|start)"
)
_RE_STAGE_NOT_INI = re.compile(r"termino|encerramento|fim |prazo final|limite|deadline|due|clos")
_RE_STAGE_FIM = re.compile(
    r"(termino|encerramento|fim |fim$|prazo final|ultimo dia|data limite|data final|fechamento|limite|prazo para|ate|deadline|due date|target date|proposals due|application deadline|submission deadline|nomination deadline|closing date|closing:|close date|closes on|closed\s*:|apply by|cutoff date|closing|submission close).*(recebimento|inscri|proposta|pre-proposta|submissao|envio|candidatura|postagem|formulario|proposal|application|apq)?"
    r"|(recebimento|inscri\w*|submissao|envio|propostas?|candidaturas?|postagem|formulario).*(ate|deadline|due|target|closing|cutoff)"
    r"|\b(deadline|due date|target date|closing date|proposals due|apply by|due|nomination deadline|application deadline)\b"
    r"|^(full|preliminary) proposals?\b"
    r"|(?:submissao|envio|recebimento)\s+(?:de|das|dos)\s+(?:pre-?propostas?|propostas?(?:\s+eletronicas?)?|versoes\s+finais|documentos)\b"
    r"|periodo\s+de\s+(?:inscri\w*|submiss\w*|recebimento)"
    r"|postagem\s+eletronica|apresentacao\s+(?:de|das)\s+propostas"
)
_RE_TIME_AFTER = re.compile(r"^\s*(?:,|;|-|as|às)?\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})?", re.IGNORECASE)
_RE_DATE_PREFIX = re.compile(r"^(?:até(?:\s+o\s+dia)?|ate(?:\s+o\s+dia)?|em|para|de|à|a|until|by|before)$")
_RE_DMY_IN_TEXT = re.compile(r"(?<!\d)(?:(\d{1,2})\s*(?:à|a|ate|até|-)\s*)?(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
_RE_ISO_IN_TEXT = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_RE_PT_IN_TEXT = re.compile(r"(?<!\d)(\d{1,2})(?:o|º|\.)?\s+de\s+([a-zA-ZçÇ]+)(?:\s+de)?\s+(\d{4})(?!\d)", re.IGNORECASE)
_RE_EN_MDY_TEXT = re.compile(r"\b([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,|\s)\s*(\d{4})(?!\d)", re.IGNORECASE)
_RE_EN_DMY_TEXT = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+),?\s+(\d{4})(?!\d)", re.IGNORECASE)
_RE_PUB_DATE = re.compile(r"publica(?:d[oa]|ção|cao)\s*(?:em|:|no dia|dia)?\s*(\d{1,2}/\d{1,2}/\d{2,4})", re.IGNORECASE)


@dataclass
class ScheduleEvent:
    etapa: str
    data: date
    hora: str | None = None
    trecho: str = ""
    doc: str | None = None
    retificado: bool = False


def mk_date(day: Any, month: Any, year: Any) -> date | None:
    try:
        d = int(day)
        m = int(month)
        y = int(year)
    except (TypeError, ValueError):
        return None
    if y < 100:
        y += 2000
    if m < 1 or m > 12 or d < 1 or d > 31 or y < 1990 or y > 2100:
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_br_date_token(token: Any) -> date | None:
    xi = normalize_text(token)
    if not xi:
        return None
    m = _RE_DMY_TOKEN.match(xi)
    if m:
        return mk_date(m.group(1), m.group(2), m.group(3))
    m = _RE_ISO_TOKEN.match(xi)
    if m:
        return mk_date(m.group(3), m.group(2), m.group(1))
    m = _RE_PT_TOKEN.match(xi)
    if m and m.group(2) in MONTHS_ALL:
        return mk_date(m.group(1), MONTHS_ALL[m.group(2)], m.group(3))
    return None


def classify_stage_label(label: str | None) -> str:
    l = normalize_text(label or "")
    if not l:
        return "outro"
    if _RE_STAGE_RES_FINAL.search(l):
        return "resultado_final"
    if _RE_STAGE_RES_PRELIM.search(l):
        return "resultado_preliminar"
    if _RE_STAGE_RECURSO.search(l):
        return "recurso"
    if _RE_STAGE_IMPL.search(l):
        return "implementacao"
    if _RE_STAGE_AVAL.search(l):
        return "avaliacao"
    if _RE_STAGE_INI.search(l) and not _RE_STAGE_NOT_INI.search(l):
        return "submissao_inicio"
    if _RE_STAGE_FIM.search(l):
        return "submissao_fim"
    return "outro"


def _extract_time_after(txt: str, end_pos: int) -> str | None:
    tail = txt[end_pos : end_pos + 24]
    m = _RE_TIME_AFTER.match(tail)
    if not m or not m.group(1):
        return None
    try:
        hh = int(m.group(1))
        mm = int(m.group(2)) if m.group(2) else 0
    except ValueError:
        return None
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return None


def _extract_row_label(flat: str, st: int, fallback_start: int = 0) -> str:
    pre = flat[max(0, st - 260) : st]
    nl_positions = [idx for idx, ch in enumerate(pre) if ch == "\n"]
    if nl_positions:
        last_nl = nl_positions[-1]
        after_nl = pre[last_nl + 1 :].strip()
        if after_nl:
            clean_pfx = re.sub(r"\s*\|\s*$", "", after_nl).strip().lower()
            if _RE_DATE_PREFIX.match(clean_pfx) and len(nl_positions) >= 2:
                start_prev = nl_positions[-3] + 1 if len(nl_positions) >= 3 else 0
                prev_chunk = pre[start_prev:last_nl].replace("\n", " ").strip()
                if prev_chunk and not re.search(r"\d{1,2}[/.]\d{1,2}[/.]\d{2,4}", prev_chunk):
                    return f"{prev_chunk} {after_nl}".strip()
            return after_nl
        before_nl = pre[:last_nl]
        prev_nl = before_nl.rfind("\n")
        return before_nl[prev_nl + 1 :].strip()
    return flat[max(fallback_start, st - 200) : st].strip()


def extract_labeled_events(text: str | None) -> list[ScheduleEvent]:
    txt = sanitize_utf8_text(text or "")
    if not txt:
        return []
    txt = txt.replace("\u00a0", " ")
    flat = re.sub(r"\r\n?", "\n", txt)
    flat = re.sub(r"[ \t]+", " ", flat)
    flat = re.sub(r" *\n *", "\n", flat)
    flat = re.sub(r"(?i)(\b\d{1,2}\s+de\s+[A-Za-zÀ-ÿçÇ]+)\s*\n\s*(?:de\s+)?(\d{4}\b)", r"\1 de \2", flat)
    flat = re.sub(r"(?i)(\b\d{4})\s*\n\s*((?:à|a|até|ate)\s+\d{1,2}\s+de\s+)", r"\1 \2", flat)

    events: list[ScheduleEvent] = []

    prev_end = 0
    for m in _RE_DMY_IN_TEXT.finditer(flat):
        st, en = m.start(), m.end()
        tok = m.group(0)
        label = _extract_row_label(flat, st, fallback_start=prev_end)
        d_end = mk_date(m.group(2), m.group(3), m.group(4))
        d_start = mk_date(m.group(1), m.group(3), m.group(4)) if m.group(1) else None
        prev_end = en
        if d_end is None:
            continue
        etapa = classify_stage_label(label)
        hora = _extract_time_after(flat, en)
        snippet = f"{label} {tok}"[:240]
        if d_start is not None:
            start_etapa = "submissao_inicio" if etapa == "submissao_fim" else etapa
            events.append(ScheduleEvent(etapa=start_etapa, data=d_start, hora=None, trecho=snippet))
        events.append(ScheduleEvent(etapa=etapa, data=d_end, hora=hora, trecho=snippet))

    for m in _RE_ISO_IN_TEXT.finditer(flat):
        d = mk_date(m.group(3), m.group(2), m.group(1))
        if d is None:
            continue
        label = _extract_row_label(flat, m.start())
        etapa = classify_stage_label(label)
        hora = _extract_time_after(flat, m.end())
        events.append(ScheduleEvent(etapa=etapa, data=d, hora=hora, trecho=f"{label} {m.group(0)}"[:240]))

    for m in _RE_PT_IN_TEXT.finditer(flat):
        m_name = normalize_text(m.group(2))
        if m_name in MONTHS_ALL:
            d = mk_date(m.group(1), MONTHS_ALL[m_name], m.group(3))
            if d is not None:
                label = _extract_row_label(flat, m.start())
                events.append(
                    ScheduleEvent(
                        etapa=classify_stage_label(label),
                        data=d,
                        hora=_extract_time_after(flat, m.end()),
                        trecho=f"{label} {m.group(0)}"[:240],
                    )
                )

    for m in _RE_EN_MDY_TEXT.finditer(flat):
        m_name = m.group(1).lower()
        if m_name in MONTHS_ALL:
            d = mk_date(m.group(2), MONTHS_ALL[m_name], m.group(3))
            if d is not None:
                label = _extract_row_label(flat, m.start())
                events.append(
                    ScheduleEvent(
                        etapa=classify_stage_label(label),
                        data=d,
                        hora=_extract_time_after(flat, m.end()),
                        trecho=f"{label} {m.group(0)}"[:240],
                    )
                )

    for m in _RE_EN_DMY_TEXT.finditer(flat):
        m_name = m.group(2).lower()
        if m_name in MONTHS_ALL:
            d = mk_date(m.group(1), MONTHS_ALL[m_name], m.group(3))
            if d is not None:
                label = _extract_row_label(flat, m.start())
                events.append(
                    ScheduleEvent(
                        etapa=classify_stage_label(label),
                        data=d,
                        hora=_extract_time_after(flat, m.end()),
                        trecho=f"{label} {m.group(0)}"[:240],
                    )
                )

    return events


def extract_publication_date(text: str | None) -> date | None:
    if not isinstance(text, str) or not text:
        return None
    m = _RE_PUB_DATE.search(text)
    if m:
        return parse_br_date_token(m.group(1))
    return None


def resolve_schedule(docs: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    empty = {
        "data_publicacao": None,
        "data_abertura": None,
        "data_limite": None,
        "eventos": [],
        "rodadas": [],
        "retificacao_aplicada": False,
        "multiplas_rodadas": False,
        "fonte_prazo": None,
    }
    if not docs:
        return empty
    ordered = sorted(docs, key=lambda d: int(d.get("ordem") or 1))
    merged: dict[str, list[ScheduleEvent]] = {}
    retif = False
    for d in ordered:
        evs = d.get("events") or []
        if not evs:
            continue
        if d.get("retificado"):
            retif = True
        stages = {e.etapa for e in evs}
        for st in stages:
            merged[st] = [
                ScheduleEvent(
                    etapa=e.etapa,
                    data=e.data,
                    hora=e.hora,
                    trecho=e.trecho,
                    doc=d.get("nome"),
                    retificado=bool(d.get("retificado")),
                )
                for e in evs
                if e.etapa == st
            ]
    if not merged:
        return empty

    all_events = [e for evs in merged.values() for e in evs]
    ini = sorted(e.data for e in merged.get("submissao_inicio", []))
    fim = sorted(merged.get("submissao_fim", []), key=lambda e: e.data)
    nrod = len(fim)
    multiplas = nrod > 1 and len(ini) > 1

    nw_date = now.astimezone(ZoneInfo(STATUS_TZ_NAME)).date() if now else None
    rodadas = []
    chosen_fim = fim[-1] if fim else None
    chosen_ini = ini[-1] if ini else None
    if multiplas:
        n = min(len(ini), nrod)
        rodadas = [{"rodada": i + 1, "inicio": ini[i], "fim": fim[i].data} for i in range(n)]
        if nw_date is not None:
            cur = [i for i, r in enumerate(rodadas) if r["inicio"] <= nw_date <= r["fim"]]
            nxt = [i for i, r in enumerate(rodadas) if r["inicio"] > nw_date]
            idx = cur[0] if cur else (nxt[0] if nxt else n - 1)
            chosen_fim = fim[idx]
            chosen_ini = rodadas[idx]["inicio"]
    elif len(ini) == 1:
        chosen_ini = ini[0]

    dl: str | None = None
    if chosen_fim is not None:
        dl = chosen_fim.data.strftime("%Y-%m-%d")
        if chosen_fim.hora:
            dl = f"{dl} {chosen_fim.hora}"

    orig_pub = [e.data for e in all_events if e.etapa == "submissao_inicio" and not e.retificado]
    pub = min(orig_pub) if orig_pub else None
    return {
        "data_publicacao": pub,
        "data_abertura": chosen_ini,
        "data_limite": dl,
        "eventos": all_events,
        "rodadas": rodadas,
        "retificacao_aplicada": retif,
        "multiplas_rodadas": multiplas,
        "fonte_prazo": chosen_fim.doc if chosen_fim else None,
        "prazo_trecho": chosen_fim.trecho if chosen_fim else None,
    }


def extract_submission_deadline_strict(text: str | None) -> date | None:
    evs = extract_labeled_events(text)
    fims = [e.data for e in evs if e.etapa == "submissao_fim"]
    return max(fims) if fims else None


_RE_CONT_SENTENCE = re.compile(
    r"([^.\n]{0,140}\b(?:fluxo\s+cont[ií]nuo|submiss[aã]o\s+cont[ií]nua|inscri[cç][oõ]es\s+cont[ií]nuas|"
    r"rolling\s+basis|accepted\s+at\s+any\s+time|continuous\s+submission|sem\s+prazo\s+limite)[^.\n]{0,140})",
    re.IGNORECASE,
)


def infer_schedule_metadata(row: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Deriva prazo_tipo (prazo/continuo/indefinido), proximo_corte e prazo_trecho a partir de texto e datas."""
    nw_date = today or datetime.now(ZoneInfo(STATUS_TZ_NAME)).date()
    dl = parse_br_date_token(row.get("data_limite"))
    if dl is None and isinstance(row.get("data_limite"), str):
        m_iso = _RE_ISO_TOKEN.match(str(row.get("data_limite") or "").strip()[:10])
        if m_iso:
            dl = mk_date(m_iso.group(3), m_iso.group(2), m_iso.group(1))
    fc = bool(int(row["fluxo_continuo"])) if str(row.get("fluxo_continuo") or "").strip().isdigit() else bool(row.get("fluxo_continuo"))
    txt = " ".join(str(row.get(k) or "") for k in ("texto_bruto", "descricao_completa", "descricao_resumida", "observacoes"))

    cur_tipo = str(row.get("prazo_tipo") or "").strip().lower()
    if cur_tipo not in {"prazo", "continuo", "indefinido"}:
        if fc:
            cur_tipo = "continuo"
        elif dl is not None:
            cur_tipo = "prazo"
        else:
            cur_tipo = "indefinido"

    trecho = str(row.get("prazo_trecho") or "").strip() or None
    prox = str(row.get("proximo_corte") or "").strip() or None

    if txt.strip() and (not trecho or (fc and not prox)):
        evs = extract_labeled_events(txt[:25000])
        fims = sorted((e for e in evs if e.etapa == "submissao_fim"), key=lambda e: e.data)
        if not trecho and fims:
            match_ev = next((e for e in reversed(fims) if dl and e.data == dl), fims[-1])
            trecho = re.sub(r"\s+", " ", match_ev.trecho).strip()[:240]
        if fc and not prox:
            fut = [e.data for e in fims if e.data >= nw_date]
            if fut:
                prox = fut[0].isoformat()
                if not trecho:
                    fut_ev = next((e for e in fims if e.data == fut[0]), None)
                    if fut_ev:
                        trecho = re.sub(r"\s+", " ", fut_ev.trecho).strip()[:240]
        if not trecho and fc:
            mc = _RE_CONT_SENTENCE.search(txt[:15000])
            if mc:
                trecho = re.sub(r"\s+", " ", mc.group(1)).strip()[:240]

    return {
        "prazo_tipo": cur_tipo,
        "proximo_corte": prox,
        "prazo_trecho": trecho,
    }
