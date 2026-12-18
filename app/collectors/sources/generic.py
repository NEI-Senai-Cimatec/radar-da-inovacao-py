"""Coletor genérico paginado para fontes sem adaptador dedicado (FACEPE, FAPEAL, FAPEMA, Transferegov, SOFTEX, FAPEMIG, FAPESC)."""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from app.collectors.transport import (
    extract_best_summary,
    extract_candidate_links,
    extract_detail_bundle,
    extract_keywords_simple,
    extract_pdf_links,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import extract_publication_date, extract_submission_deadline_strict
from app.domain.status import status_today
from app.domain.text_search import normalize_text, normalize_ws

_SIGNAL_RE = re.compile(
    r"edital|chamada|chamamento|fomento|bolsa|grant|fellowship|subvencao|selecao|oportunidade|apoio|inovacao|pesquisa",
    re.IGNORECASE,
)
_IGNORE_RE = re.compile(
    r"politica.?de.?privacidade|termos.?de.?uso|ouvidoria|fale.?conosco|mapa.?do.?site|acessibilidade|facebook|instagram|linkedin|youtube|twitter",
    re.IGNORECASE,
)


def _extract_listing_candidates(html_text: str, page_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, "lxml")
    cands: list[dict[str, str]] = []
    seen: set[str] = set()

    for block in soup.select("article, .card, .cards-item, .views-row, .resultado, .result, .entry, .post, .item, .list-item, tr"):
        txt = normalize_ws(block.get_text(" ", strip=True))
        if len(txt) < 35 or not _SIGNAL_RE.search(txt):
            continue
        a = block.select_one("a[href]")
        if not a:
            continue
        href = resolve_url(page_url, a.get("href"))
        if not href or _IGNORE_RE.search(href):
            continue
        tit = normalize_ws(a.get_text(" ", strip=True)) or txt[:120]
        if len(tit) < 10:
            continue
        if href not in seen:
            seen.add(href)
            cands.append({"titulo": tit, "url": href, "summary": txt[:500]})

    if not cands:
        for lk in extract_candidate_links(html_text, page_url):
            if len(lk["text"]) >= 15 and _SIGNAL_RE.search(f"{lk['text']} {lk['href']}") and not _IGNORE_RE.search(lk["href"]):
                if lk["href"] not in seen:
                    seen.add(lk["href"])
                    cands.append({"titulo": lk["text"], "url": lk["href"], "summary": lk["text"]})

    if not cands:
        for pdf in extract_pdf_links(html_text, page_url):
            name = pdf.split("/")[-1].split("?")[0]
            if _SIGNAL_RE.search(name) and pdf not in seen:
                seen.add(pdf)
                cands.append({"titulo": name, "url": pdf, "pdf": pdf, "summary": name})

    return cands


def _detect_next_page(html_text: str, current_url: str) -> str | None:
    soup = BeautifulSoup(html_text, "lxml")
    rel_next = soup.select_one("a[rel='next']")
    if rel_next and rel_next.get("href"):
        return resolve_url(current_url, rel_next.get("href"))
    for a in soup.select("a[href]"):
        t = normalize_text(a.get_text(" ", strip=True))
        if t in {"proxima", "proximo", "next", ">", ">>"} or re.search(r"pr[oó]xim[oa]", t):
            u = resolve_url(current_url, a.get("href"))
            if u and u != current_url:
                return u
    return None


def collect_generic_official(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    sid = source_row.get("id_fonte") or "generic"
    ent = source_row.get("sigla") or source_row.get("nome_fonte") or sid.upper()
    first_url = source_row.get("url_oportunidades") or source_row.get("url_principal") or ""
    if not first_url:
        return {"records": [], "paginas": 0, "state": "erro_parser", "mensagem": "URL ausente"}

    current_url: str | None = first_url
    seen_pages: set[str] = set()
    all_cands: list[dict[str, str]] = []
    pages_visited = 0

    while current_url and current_url not in seen_pages and pages_visited < max_pages and len(all_cands) < max_records * 2:
        seen_pages.add(current_url)
        res = safe_request_page(current_url, timeout=20.0, use_browser_fallback=True)
        if not res.get("ok"):
            if pages_visited == 0:
                return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": res.get("error")}
            break
        pages_visited += 1
        cands = _extract_listing_candidates(res["html"], res.get("final_url") or current_url)
        all_cands.extend(cands)
        current_url = _detect_next_page(res["html"], res.get("final_url") or current_url)

    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    pais = source_row.get("pais") or "Brasil"
    for c in all_cands:
        u = c["url"]
        if u in seen_urls:
            continue
        seen_urls.add(u)
        is_pdf = u.lower().endswith(".pdf") or bool(c.get("pdf"))
        if is_pdf:
            ptxt = extract_text_from_pdf_url(u, max_pages=20)
            combined = f"{c['summary']}\n\n{ptxt}".strip() if ptxt else c["summary"]
            bun = {
                "ok": True,
                "url": u,
                "title": c["titulo"],
                "summary": extract_best_summary(ptxt or combined, title=c["titulo"], max_chars=700) or c["summary"],
                "text": combined[:45000],
                "pdfs": [u],
                "deadline": None,
                "valor_financiado": parse_money_text(combined, pais_origem=pais),
            }
        else:
            bun = extract_detail_bundle(u, fallback_title=c["titulo"], use_browser_fallback=True, pais_origem=pais, follow_subpages=True)
        if not bun.get("ok"):
            continue
        full_txt = bun.get("text") or c["summary"]
        dl = bun.get("deadline") or (extract_submission_deadline_strict(full_txt).isoformat() if extract_submission_deadline_strict(full_txt) else None)
        pub = extract_publication_date(full_txt)
        best_sum = bun.get("summary") or extract_best_summary(full_txt, html_text=bun.get("html") or "", title=bun.get("title") or c["titulo"], max_chars=700) or c["summary"]
        val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem=pais)
        records.append(make_base_record(
            id_registro=make_id(sid, u, bun.get("title") or c["titulo"]),
            entidade=ent,
            pais_origem=pais,
            titulo=(bun.get("title") or c["titulo"])[:300],
            descricao_resumida=best_sum[:700],
            descricao_completa=full_txt[:4000],
            palavras_chave=extract_keywords_simple(full_txt),
            instituicao_financiadora=source_row.get("nome_fonte") or ent,
            valor_financiado=val_fin,
            data_publicacao=pub.isoformat() if pub else None,
            data_limite=dl,
            status_oportunidade="aberto" if (dl and dl >= status_today().isoformat()) else "desconhecido",
            link_origem=first_url,
            link_detalhe=bun.get("url") or u,
            link_documento_pdf=(bun.get("pdfs") or [None])[0],
            idioma=source_row.get("idioma") or "pt",
            texto_bruto=full_txt[:40000],
            fonte_oficial=sid,
        ))
        if len(records) >= max_records:
            break

    state = "sucesso" if records else ("vazio_confirmado" if all_cands else "erro_parser")
    return {"records": records, "paginas": pages_visited, "state": state}
