"""Rastreador automático de eventos e congressos acadêmicos para a sub-aba Universidade SENAI CIMATEC."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from bs4 import BeautifulSoup

from app.collectors.transport import (
    extract_best_summary,
    extract_candidate_links,
    extract_meta_title,
    extract_structured_page_text,
    safe_request_page,
)
from app.db.repository import upsert_tracked_eventos
from app.domain.schedule import extract_submission_deadline_strict
from app.domain.text_search import normalize_ws

_DATE_SPAN_RE = re.compile(
    r"(?:\b\d{1,2}(?:\s*,\s*\d{1,2}|\s+e\s+\d{1,2}|\s*(?:a|à|até|-|–)\s*\d{1,2})?\s*(?:/\d{1,2}/\d{4}|de\s+[a-zA-ZçÇ]+\s+de\s+20\d{2})"
    r"|\b\d{1,2}/\d{1,2}/20\d{2}\s*(?:a|à|até|-|–)\s*\d{1,2}/\d{1,2}/20\d{2}\b)",
    re.IGNORECASE,
)

_LOCATION_BR_RE = re.compile(
    r"(?:Foz do Iguaçu/PR|Vitória\s*[-–/]\s*(?:ES|Espírito Santo)|Brasília\s*[-–/]\s*DF|Ananindeua\s*[-–/]\s*Par[aá]|"
    r"Rio de Janeiro\s*[-–/]\s*RJ|Salvador\s*[-–/]\s*BA|São Paulo\s*[-–/]\s*SP|"
    r"Universidade\s+(?:Federal|do\s+Estado)[^.\n,;]{0,65})",
    re.IGNORECASE,
)


def _extract_date_period(text: str) -> str | None:
    if not text:
        return None
    hits: list[str] = []
    for m in _DATE_SPAN_RE.finditer(text):
        tok = normalize_ws(m.group(0))
        if tok and tok not in hits:
            hits.append(tok)
        if len(hits) >= 2:
            break
    return " · ".join(hits) if hits else None


def _extract_modality(text: str) -> str:
    low = (text or "").lower()
    has_virt = bool(re.search(r"\b(virtual|online|remoto|evento\s+remoto|webinar)\b", low))
    has_stream = bool(re.search(r"transmiss[aã]o\s+(?:online|ao\s+vivo)|ao\s+vivo", low))
    has_pres = bool(re.search(r"\bpresencial\b|foz do igua[çc]u|vit[oó]ria/es|bras[ií]lia-?df|uerj|ananindeua", low))
    if has_pres and (has_virt or has_stream):
        return "Presencial (com transmissão)" if has_stream and not has_virt else "Híbrido (Virtual e Presencial)"
    if has_virt:
        return "Online / Remoto"
    if has_pres:
        return "Presencial"
    return "A confirmar"


def _extract_participants(text: str, default_pub: str) -> str:
    if text:
        m = re.search(
            r"(?:p[uú]blico[-\s]?alvo|destinado\s+a|promover\s+o\s+encontro\s+de|estimular\s+o\s+interc[aâ]mbio\s+entre|"
            r"voltado\s+(?:a|para))\s*[:\-]?\s*([^.\n]{18,180})",
            text,
            re.IGNORECASE,
        )
        if m:
            cand = normalize_ws(m.group(1)).strip(" .,:;-()")
            if len(cand) >= 18 and not re.search(r"\b(?:chegar|viajar|dia\s+\d+|hor[aá]rio|local)\b", cand, re.IGNORECASE):
                return cand[0].upper() + cand[1:]
    return default_pub


def _clean_event_desc(raw: str | None, fallback: str = "") -> str:
    s = normalize_ws(raw or fallback or "")
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s[:450]


def _collect_anpec() -> list[dict[str, Any]]:
    url = "https://en.anpec.org.br/"
    res = safe_request_page(url, timeout=20.0, use_browser_fallback=False)
    if not res.get("ok"):
        return []
    html = res["html"]
    txt = extract_structured_page_text(html)
    tit = extract_meta_title(html) or "Encontro Nacional de Economia (ANPEC)"

    sub_txt = ""
    sub_res = safe_request_page("https://en.anpec.org.br/submissions.php", timeout=15.0, use_browser_fallback=False)
    if sub_res.get("ok"):
        sub_txt = extract_structured_page_text(sub_res["html"])
    dl = extract_submission_deadline_strict(f"{sub_txt}\n{txt}")

    loc_m = _LOCATION_BR_RE.search(txt)
    return [{
        "nome": tit,
        "sigla": "ANPEC",
        "area": "Economia",
        "assunto": "Teoria Econômica, Economia Política, Econometria e Realidade Nacional",
        "participantes": _extract_participants(txt, "Economistas, pesquisadores, professores e pós-graduandos"),
        "modalidade": _extract_modality(txt),
        "instituicao_organizadora": "ANPEC - Associação Nacional dos Centros de Pós-Graduação em Economia",
        "data_evento": _extract_date_period(txt) or "Dezembro (anual)",
        "prazo_submissao": dl.strftime("%d/%m/%Y") if dl else None,
        "local_evento": loc_m.group(0) if loc_m else "Brasil",
        "url": url,
        "descricao": _clean_event_desc(
            next((p for p in re.split(r"\n+", txt) if "promovido anualmente pela anpec" in p.lower()), "")
            or extract_best_summary(txt, html_text=html, title=tit, max_chars=450)
        ),
        "fonte_url": url,
    }]


def _collect_abein() -> list[dict[str, Any]]:
    url = "http://www.abein.org/pagina.php?slug=xi-enei-2027"
    res = safe_request_page(url, timeout=20.0, use_browser_fallback=False)
    if not res.get("ok"):
        return []
    html = res["html"]
    txt = extract_structured_page_text(html)

    datas_txt = ""
    r_dt = safe_request_page("http://www.abein.org/xi-enei-datas-importantes", timeout=15.0, use_browser_fallback=False)
    if r_dt.get("ok"):
        datas_txt = extract_structured_page_text(r_dt["html"])
    dl = extract_submission_deadline_strict(datas_txt) or extract_submission_deadline_strict(txt)

    areas_txt = ""
    r_ar = safe_request_page("http://www.abein.org/xi-enei-areas-tematicas", timeout=15.0, use_browser_fallback=False)
    if r_ar.get("ok"):
        areas_txt = extract_structured_page_text(r_ar["html"])
    temas = [normalize_ws(m) for m in re.findall(r"\b\d+\.\s+([^\n]{8,70})", areas_txt)]
    assunto = "; ".join(temas[:4]) if temas else "Economia Industrial, Inovação, CT&I e Competitividade"

    loc_m = _LOCATION_BR_RE.search(txt)
    loc = "UFES – Campus Goiabeiras, Vitória/ES" if "vitória" in txt.lower() else (loc_m.group(0) if loc_m else "Brasil")
    tit = "XI Encontro Nacional de Economia Industrial e Inovação (XI ENEI 2027)"
    return [{
        "nome": tit,
        "sigla": "XI ENEI",
        "area": "Economia Industrial e Inovação",
        "assunto": assunto,
        "participantes": _extract_participants(txt, "Pesquisadores, docentes, estudantes e especialistas em economia industrial e inovação"),
        "modalidade": _extract_modality(txt),
        "instituicao_organizadora": "ABEIN / UFES",
        "data_evento": _extract_date_period(txt) or "18 a 21/05/2027",
        "prazo_submissao": dl.strftime("%d/%m/%Y") if dl else None,
        "local_evento": loc,
        "url": url,
        "descricao": extract_best_summary(txt, html_text=html, title=tit, max_chars=450),
        "fonte_url": url,
    }]


def _collect_sbap_ebap() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    targets = (
        ("https://sbap.org.br/ebap2026/", "EBAP 2026", "XIII Encontro Brasileiro de Administração Pública (EBAP 2026)", "https://sbap.org.br/editais/chamada-de-trabalhos/"),
        ("https://www.ebap.sbap.org.br/encontro-brasileiro-de-administracao-publica-517762/", "EBAP 2025", "XII Encontro Brasileiro de Administração Pública (EBAP 2025)", None),
    )
    for u, sigla, fallback_tit, sub_u in targets:
        res = safe_request_page(u, timeout=20.0, use_browser_fallback=False)
        if not res.get("ok"):
            continue
        html = res["html"]
        txt = extract_structured_page_text(html)
        dl = extract_submission_deadline_strict(txt)
        if dl is None and sub_u:
            r_sub = safe_request_page(sub_u, timeout=15.0, use_browser_fallback=False)
            if r_sub.get("ok"):
                dl = extract_submission_deadline_strict(extract_structured_page_text(r_sub["html"]))

        loc_m = _LOCATION_BR_RE.search(txt)
        loc = loc_m.group(0) if loc_m else ("Brasília/DF" if "2026" in sigla else "Ananindeua/PA")
        if "escola de governo" in txt.lower() and "brasília" in txt.lower():
            loc = "Brasília/DF (ISC/TCU)"
        tema = "Pacto Federativo e Municípios · Administração Pública" if "pacto federativo" in txt.lower() else "Administração Pública e Políticas Públicas"
        items.append({
            "nome": fallback_tit,
            "sigla": sigla,
            "area": "Administração Pública",
            "assunto": tema,
            "participantes": _extract_participants(txt, "Acadêmicos, pesquisadores, professores e gestores de Administração Pública"),
            "modalidade": _extract_modality(txt),
            "instituicao_organizadora": "SBAP - Sociedade Brasileira de Administração Pública",
            "data_evento": _extract_date_period(txt) or ("Junho/2026" if "2026" in sigla else "21/05/2025 a 23/05/2025"),
            "prazo_submissao": dl.strftime("%d/%m/%Y") if dl else ("Edição encerrada" if "encerr" in txt.lower() else None),
            "local_evento": loc,
            "url": u,
            "descricao": _clean_event_desc(
                next((p for p in re.split(r"\n+", txt) if len(p) >= 90 and "encontro brasileiro de administra" in p.lower()), "")
                or extract_best_summary(txt, html_text=html, title=fallback_tit, max_chars=450)
            ),
            "fonte_url": u,
        })
    return items


def _collect_enap() -> list[dict[str, Any]]:
    origin_url = "https://www.enap.gov.br/educacao-e-capacitacao/programa-de-aperfeicoamento-para-carreiras/eventos/"
    busca_url = "https://enap.gov.br/busca/?q=&tipo=eventos&ordenacao=recentes"
    safe_request_page(origin_url, timeout=15.0, use_browser_fallback=False)
    res = safe_request_page(busca_url, timeout=20.0, use_browser_fallback=False)
    if not res.get("ok"):
        return []

    cands = [
        lk for lk in extract_candidate_links(res["html"], busca_url)
        if "suap.enap.gov.br/vitrine/" in lk["href"].lower()
        and not re.search(r"banca de qualifica|banca de defesa", lk["text"], re.IGNORECASE)
    ]
    if not cands:
        cands = [lk for lk in extract_candidate_links(res["html"], busca_url) if "suap.enap.gov.br/vitrine/" in lk["href"].lower()]

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for lk in cands[:5]:
        u = lk["href"]
        if u in seen:
            continue
        seen.add(u)
        det = safe_request_page(u, timeout=15.0, use_browser_fallback=False)
        if not det.get("ok"):
            continue
        txt = extract_structured_page_text(det["html"])
        tit = extract_meta_title(det["html"]) or re.sub(r"^Evento\s+", "", lk["text"], flags=re.IGNORECASE)
        tit = re.sub(r"\s*[—–-]\s*Enap\s*$", "", tit, flags=re.IGNORECASE).strip()
        dl = extract_submission_deadline_strict(txt)
        items.append({
            "nome": tit,
            "sigla": "ENAP",
            "area": "Gestão Pública e Inovação",
            "assunto": extract_best_summary(txt, html_text=det["html"], title=tit, max_chars=220),
            "participantes": _extract_participants(txt, "Servidores públicos, gestores, pesquisadores e interessados em inovação no setor público"),
            "modalidade": _extract_modality(txt),
            "instituicao_organizadora": "ENAP - Escola Nacional de Administração Pública",
            "data_evento": _extract_date_period(txt) or "Consultar agenda ENAP",
            "prazo_submissao": dl.strftime("%d/%m/%Y") if dl else "Inscrições via Vitrine ENAP",
            "local_evento": "Online / ENAP (Brasília/DF)" if "remoto" in txt.lower() or "online" in txt.lower() else "ENAP - Brasília/DF",
            "url": u,
            "descricao": _clean_event_desc(extract_best_summary(txt, html_text=det["html"], title=tit, max_chars=450)),
            "fonte_url": u,
        })
        if len(items) >= 4:
            break
    return items


def _collect_sep_alacip() -> list[dict[str, Any]]:
    sep_url = "https://www.sep.org.br/01_sites/01/index.php"
    alacip_url = (
        "https://alacip.org/xxxi-encontro-nacional-de-economia-politica-da-sociedade-brasileira-de-economia-politica-sep-"
        "universidade-do-estado-do-rio-de-janeiro-uerj-brasil/"
    )
    r_sep = safe_request_page(sep_url, timeout=15.0, use_browser_fallback=False)
    r_ala = safe_request_page(alacip_url, timeout=15.0, use_browser_fallback=False)
    if not r_sep.get("ok") and not r_ala.get("ok"):
        return []

    html_ala = r_ala.get("html") or ""
    txt_ala = extract_structured_page_text(html_ala)
    txt_sep = extract_structured_page_text(r_sep.get("html") or "")
    combined = f"{txt_ala}\n\n{txt_sep}"

    sub_dl = extract_submission_deadline_strict(combined)
    loc_m = _LOCATION_BR_RE.search(combined)
    loc = "UERJ - Rio de Janeiro/RJ" if "uerj" in combined.lower() else (loc_m.group(0) if loc_m else "Brasil")
    tit = "XXXI Encontro Nacional de Economia Política (ENEP / SEP)"
    return [{
        "nome": tit,
        "sigla": "XXXI ENEP / SEP",
        "area": "Economia Política",
        "assunto": "Economia Política, Teoria Econômica Heterodoxa, Desenvolvimento e Sociedade",
        "participantes": _extract_participants(combined, "Economistas, cientistas sociais, professores, pesquisadores e estudantes"),
        "modalidade": _extract_modality(combined),
        "instituicao_organizadora": "SEP - Sociedade Brasileira de Economia Política / UERJ",
        "data_evento": _extract_date_period(combined) or "Consultar calendário SEP/ENEP",
        "prazo_submissao": sub_dl.strftime("%d/%m/%Y") if sub_dl else "Ver Chamada de Trabalhos SEP",
        "local_evento": loc,
        "url": sep_url,
        "descricao": extract_best_summary(combined, html_text=html_ala, title=tit, max_chars=450),
        "fonte_url": alacip_url,
    }]


def _collect_ecoeco() -> list[dict[str, Any]]:
    url = "https://ecoeco.org.br/"
    res = safe_request_page(url, timeout=20.0, use_browser_fallback=False)
    if not res.get("ok"):
        return []
    html = res["html"]
    soup = BeautifulSoup(html, "lxml")

    items: list[dict[str, Any]] = []
    seen_u: set[str] = set()
    event_cands: list[dict[str, str]] = []
    for a in soup.select("main a[href], article a[href], h2 a[href], .entry-title a[href]"):
        href = str(a.get("href") or "").strip()
        tit = normalize_ws(a.get_text(" ", strip=True))
        if not href or not tit or href in seen_u or "#respond" in href:
            continue
        if re.search(r"anais|encontros_ecoeco|boletim|estatuto|diretoria", f"{tit} {href}", re.IGNORECASE):
            continue
        if re.search(r"encontro|escola|sess[õo]es\s+tem[aá]ticas|chamada|congresso", f"{tit} {href}", re.IGNORECASE):
            seen_u.add(href)
            event_cands.append({"href": href, "title": tit})

    for c in event_cands[:3]:
        det = safe_request_page(c["href"], timeout=15.0, use_browser_fallback=False)
        txt = extract_structured_page_text(det["html"]) if det.get("ok") else ""
        if not txt:
            txt = extract_structured_page_text(html)
        dl = extract_submission_deadline_strict(txt)
        items.append({
            "nome": c["title"],
            "sigla": "ECOECO",
            "area": "Economia Ecológica e Sustentabilidade",
            "assunto": "Economia Ecológica, Mudanças Climáticas, Adaptação e Desenvolvimento Sustentável",
            "participantes": _extract_participants(txt, "Pesquisadores, docentes, estudantes e lideranças em sustentabilidade e economia ecológica"),
            "modalidade": _extract_modality(txt),
            "instituicao_organizadora": "ECOECO - Sociedade Brasileira de Economia Ecológica",
            "data_evento": _extract_date_period(txt) or "Bienal (anos ímpares / 2º semestre)",
            "prazo_submissao": dl.strftime("%d/%m/%Y") if dl else None,
            "local_evento": (_LOCATION_BR_RE.search(txt).group(0) if _LOCATION_BR_RE.search(txt) else "Brasil"),
            "url": c["href"],
            "descricao": _clean_event_desc(extract_best_summary(txt, html_text=det.get("html") or html, title=c["title"], max_chars=450)),
            "fonte_url": c["href"],
        })
    return items


EVENT_COLLECTORS = (
    ("anpec", _collect_anpec),
    ("abein", _collect_abein),
    ("sbap_ebap", _collect_sbap_ebap),
    ("enap", _collect_enap),
    ("sep_alacip", _collect_sep_alacip),
    ("ecoeco", _collect_ecoeco),
)


def collect_all_eventos(db: Any) -> dict[str, Any]:
    """Executa todos os rastreadores de eventos acadêmicos em paralelo e persiste em eventos_universidade."""
    collected: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=min(6, len(EVENT_COLLECTORS))) as pool:
        fut_map = {pool.submit(fn): name for name, fn in EVENT_COLLECTORS}
        for fut in as_completed(fut_map):
            name = fut_map[fut]
            try:
                rows = fut.result(timeout=45)
                if rows:
                    collected.extend(rows)
            except Exception as exc:
                errors.append({"fonte": name, "erro": str(exc)})
    saved = upsert_tracked_eventos(db, collected)["saved"] if collected else 0
    return {"total_found": len(collected), "saved": saved, "errors": errors}
