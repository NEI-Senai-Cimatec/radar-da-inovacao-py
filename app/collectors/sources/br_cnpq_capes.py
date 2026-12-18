"""Coletores federais BR de fomento acadêmico: CNPq e CAPES."""
from __future__ import annotations

import os
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.sources.generic import collect_generic_official
from app.collectors.transport import (
    build_scrape_headers,
    extract_best_summary,
    extract_detail_bundle,
    extract_text_from_doc_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import extract_submission_deadline_strict
from app.domain.status import clean_opportunity_text, parse_date_safe, status_today
from app.domain.text_search import normalize_ws


def collect_cnpq(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 25) -> dict[str, Any]:
    abertas_url = "https://www.gov.br/cnpq/pt-br/chamadas/abertas-para-submissao"
    busca_url = "https://www.gov.br/cnpq/pt-br/chamadas/Busca_abertas"
    cands: list[dict[str, Any]] = []
    seen: set[str] = set()
    pages_visited = 0

    r1 = safe_request_page(abertas_url, use_browser_fallback=False)
    if r1.get("ok"):
        pages_visited += 1
        soup = BeautifulSoup(r1["html"], "lxml")
        for item in soup.select("div.item"):
            a = item.select_one("h2.headline a, h2 a.summary, a[href]")
            if not a:
                continue
            det_u = resolve_url(abertas_url, a.get("href"))
            tit = normalize_ws(a.get_text(" ", strip=True))
            pdf_a = item.select_one("a[href$='.pdf']")
            pdf_u = resolve_url(abertas_url, pdf_a.get("href")) if pdf_a else None
            key = det_u or pdf_u or tit
            if key and key not in seen:
                seen.add(key)
                cands.append({"titulo": tit, "detail_url": det_u, "pdf_url": pdf_u, "source_text": normalize_ws(item.get_text(" ", strip=True))})

    empty_streak = 0
    for pg_no in range(max_pages):
        u_pg = f"{busca_url}?b_start:int={pg_no * 5}"
        rp = safe_request_page(u_pg, use_browser_fallback=False)
        if not rp.get("ok"):
            break
        pages_visited += 1
        soup = BeautifulSoup(rp["html"], "lxml")
        arts = soup.select("article.contenttype-document")
        if not arts:
            empty_streak += 1
            if empty_streak >= 2:
                break
            continue
        empty_streak = 0
        for art in arts:
            a = art.select_one("h2.tileHeadline a, h2 a, a[href]")
            if not a:
                continue
            det_u = resolve_url(u_pg, a.get("href"))
            tit = normalize_ws(a.get_text(" ", strip=True))
            if det_u and det_u not in seen:
                seen.add(det_u)
                cands.append({"titulo": tit, "detail_url": det_u, "pdf_url": None, "source_text": normalize_ws(art.get_text(" ", strip=True))})
        if len(cands) >= max_records:
            break

    max_det = int(os.getenv("CNPQ_MAX_DETAIL_FETCHES", str(max_records)) or max_records)
    records: list[dict[str, Any]] = []
    for idx, c in enumerate(cands[:max_records]):
        full_txt = c["source_text"]
        pdf_u = c.get("pdf_url")
        det_u = c.get("detail_url")
        det_html = ""
        dl = None
        val_fin = parse_money_text(full_txt, pais_origem="Brasil")
        if idx < max_det and det_u:
            bun = extract_detail_bundle(det_u, c["titulo"], use_browser_fallback=False, pais_origem="Brasil", follow_subpages=True)
            if bun.get("ok"):
                full_txt = f"{bun['text']}\n\n{full_txt}"
                det_html = bun.get("html") or ""
                if bun.get("pdfs"):
                    pdf_u = bun["pdfs"][0]
                if bun.get("deadline"):
                    dl = parse_date_safe(bun["deadline"])
                val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
        if pdf_u and (dl is None or val_fin is None):
            ptxt = extract_text_from_doc_url(pdf_u, max_pages=25)
            if ptxt:
                full_txt = f"{full_txt}\n\n[Documento CNPq]: {ptxt[:22000]}"
                if dl is None:
                    dl = extract_submission_deadline_strict(ptxt)
                if val_fin is None:
                    val_fin = parse_money_text(ptxt, pais_origem="Brasil")
        if dl is None:
            dl = extract_submission_deadline_strict(full_txt)
        best_sum = extract_best_summary(full_txt, html_text=det_html, title=c["titulo"], max_chars=700)
        cleaned_sum = clean_opportunity_text(best_sum or full_txt, titulo=c["titulo"])[:700]
        records.append(make_base_record(
            id_registro=make_id("cnpq", c["titulo"], det_u or pdf_u),
            entidade="CNPq",
            pais_origem="Brasil",
            titulo=c["titulo"],
            descricao_resumida=cleaned_sum or c["titulo"],
            descricao_completa=clean_opportunity_text(full_txt)[:4000] or full_txt[:4000],
            instituicao_financiadora="Conselho Nacional de Desenvolvimento Científico e Tecnológico - CNPq",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "aberto",
            link_origem=busca_url,
            link_detalhe=det_u or abertas_url,
            link_documento_pdf=pdf_u,
            idioma="pt",
            localidade="Brasil",
            texto_bruto=full_txt[:40000],
            fonte_oficial="cnpq",
        ))
    return {"records": records, "paginas": pages_visited, "state": "sucesso" if records else "vazio_confirmado"}


def collect_capes(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 25) -> dict[str, Any]:
    excl_re = re.compile(
        r"altera|retifica|prorroga|resultado|errata|anexo|ata\s|lista|planilha|formulario|termo|modelo\s+de|ato\s+n|portaria|resolucao|cop[- ]?30|produtos\s+digitais",
        re.IGNORECASE,
    )
    items: list[dict[str, Any]] = []
    b_start = 0
    pg_count = 0

    for _ in range(max_pages):
        api_url = (
            "https://www.gov.br/capes/++api++/pt-br/@search"
            f"?path=/pt-br/centrais-de-conteudo/editais&sort_on=effective&sort_order=descending&b_start={b_start}&b_size=50"
        )
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(api_url, headers=build_scrape_headers(accept="application/json, */*"))
            if r.status_code != 200 or not r.content:
                break
            js = r.json()
        except Exception:
            break
        pg_count += 1
        for it in (js.get("items") or []):
            tit = str(it.get("title") or "").strip()
            if it.get("mime_type") == "application/pdf" and len(tit) >= 10 and not excl_re.search(tit):
                items.append(it)
            if len(items) >= max_records:
                break
        if len(items) >= max_records or not (js.get("batching") or {}).get("next"):
            break
        b_start += 50

    if not items:
        return collect_generic_official(source_row, max_pages=max_pages, max_records=max_records)

    records: list[dict[str, Any]] = []
    for it in items[:max_records]:
        at_id = str(it.get("@id") or "")
        tit = re.sub(r"\s+", " ", str(it.get("title") or at_id.split("/")[-1])).strip()
        pdf_url = f"{at_id.rstrip('/')}/@@download/file" if at_id else ""
        pdf_txt = extract_text_from_doc_url(pdf_url, max_pages=25) if pdf_url else ""
        dl = extract_submission_deadline_strict(pdf_txt)
        pub = parse_date_safe(str(it.get("effective") or "").split("T")[0])
        capes_sum = extract_best_summary(pdf_txt, title=tit, max_chars=700) if pdf_txt else tit
        records.append(make_base_record(
            id_registro=make_id("capes", tit, at_id),
            entidade="CAPES",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=capes_sum,
            descricao_completa=pdf_txt[:4000] if pdf_txt else tit,
            instituicao_financiadora="Coordenação de Aperfeiçoamento de Pessoal de Nível Superior - CAPES",
            valor_financiado=parse_money_text(pdf_txt, pais_origem="Brasil"),
            data_publicacao=pub.isoformat() if pub else None,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
            link_origem="https://www.gov.br/capes/pt-br/assuntos/editais-e-resultados-capes",
            link_detalhe=at_id,
            link_documento_pdf=pdf_url or None,
            idioma="pt",
            localidade="Brasil",
            texto_bruto=pdf_txt[:30000] if pdf_txt else None,
            fonte_oficial="capes",
        ))
    return {"records": records, "paginas": pg_count, "state": "sucesso" if records else "vazio_confirmado"}
