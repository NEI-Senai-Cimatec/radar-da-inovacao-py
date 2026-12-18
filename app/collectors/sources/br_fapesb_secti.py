"""Coletores estaduais Bahia: FAPESB e SECTI-BA."""
from __future__ import annotations

import base64
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    extract_best_summary,
    extract_candidate_links,
    extract_meta_title,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import extract_submission_deadline_strict
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_ws
from app.services.ai_client import ai_request_vision


def collect_fapesb(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 25) -> dict[str, Any]:
    urls = (
        "https://www.ba.gov.br/fapesb/editais/all/Abertos",
        "https://www.ba.gov.br/fapesb/editais",
        "https://www.fapesb.ba.gov.br/category/edital/",
    )
    items: list[dict[str, str]] = []
    origin_url = urls[0]
    seen: set[str] = set()

    for u in urls:
        res = safe_request_page(u, use_browser_fallback=True)
        if not res.get("ok"):
            continue
        soup = BeautifulSoup(res["html"], "lxml")
        for tr in soup.select("table tbody tr"):
            a = tr.select_one("a[href*='/fapesb/'], a[href]")
            if not a:
                continue
            tit = normalize_ws(a.get_text(" ", strip=True))
            href = resolve_url(u, a.get("href"))
            if not tit or not href or re.search(r"^(errata|retifica|resultado)", tit, re.IGNORECASE):
                continue
            tds = tr.select("td")
            resumo = normalize_ws(tds[1].get_text(" ", strip=True)) if len(tds) >= 2 else tit
            if href not in seen:
                seen.add(href)
                items.append({"titulo": tit, "url": href, "resumo": resumo})
        for ed in soup.select("#tab1 .edital-item"):
            a = ed.select_one(".edital-title a")
            if not a:
                continue
            tit = normalize_ws(a.get_text(" ", strip=True))
            href = resolve_url(u, a.get("href"))
            if tit and href and href not in seen and not re.search(r"errata|retifica|prorrog", tit, re.IGNORECASE):
                seen.add(href)
                p = ed.select_one("p")
                items.append({"titulo": tit, "url": href, "resumo": normalize_ws(p.get_text(" ", strip=True)) if p else tit})
        if items:
            origin_url = u
            break

    records: list[dict[str, Any]] = []
    for it in items[:max_records]:
        det = safe_request_page(it["url"], use_browser_fallback=True)
        dl = None
        pdfs: list[str] = []
        txt = it["resumo"]
        st_of = "aberto"
        if det.get("ok"):
            txt = extract_structured_page_text(det["html"])
            dl = extract_submission_deadline_strict(txt)
            pdfs = extract_pdf_links(det["html"], det.get("final_url") or it["url"])
            if dl is None and pdfs:
                for p_u in pdfs[:4]:
                    if "resultado" in p_u.lower():
                        continue
                    ptxt = extract_text_from_pdf_url(p_u, max_pages=12)
                    if ptxt:
                        dl = extract_submission_deadline_strict(ptxt)
                        txt = f"{txt}\n\n{ptxt[:15000]}"
                        if dl:
                            break
            if dl is None:
                soup_d = BeautifulSoup(det["html"], "lxml")
                img = soup_d.select_one("img[alt*='edital' i], img[src*='cronogram' i], main img")
                if img and img.get("src"):
                    img_u = resolve_url(it["url"], img["src"])
                    try:
                        with httpx.Client(timeout=15.0) as client:
                            ri = client.get(img_u)
                        if ri.status_code == 200 and 1500 < len(ri.content) <= 1_500_000:
                            b64 = base64.b64encode(ri.content).decode()
                            ans = ai_request_vision("Extraia apenas a data limite de submissão desta imagem no formato YYYY-MM-DD ou NULL.", b64)
                            if ans:
                                dl = parse_date_safe(ans.strip())
                    except Exception:
                        pass
            if re.search(r"situa[cç][aã]o\s*:?\s*fechad|resultado final", txt, re.IGNORECASE):
                st_of = "encerrado"

        records.append(make_base_record(
            id_registro=make_id("fapesb", it["url"], it["titulo"]),
            entidade="FAPESB",
            pais_origem="Brasil",
            titulo=it["titulo"],
            descricao_resumida=(extract_best_summary(txt, html_text=(det["html"] if det.get("ok") else ""), title=it["titulo"], max_chars=700) or it["resumo"][:700] or txt[:700]),
            descricao_completa=txt[:4000],
            tipo_oportunidade="Fomento à pesquisa",
            palavras_chave="edital",
            instituicao_financiadora="Fundação de Amparo à Pesquisa do Estado da Bahia",
            valor_financiado=parse_money_text(txt, pais_origem="Brasil"),
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="encerrado" if st_of == "encerrado" else ("aberto" if (dl and dl >= status_today()) else "desconhecido"),
            status_oficial=st_of,
            link_origem=origin_url,
            link_detalhe=it["url"],
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="pt",
            localidade="Bahia",
            texto_bruto=txt[:30000],
            fonte_oficial="fapesb",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_secti_bahia(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    endpoints = (
        "https://www.ba.gov.br/secti/",
        "https://www.ba.gov.br/secti/transparencia-ativa",
        "https://www.ba.gov.br/secti/editais",
        "https://www.ba.gov.br/secti/busca?search_api_fulltext=chamamento",
        "https://www.ba.gov.br/secti/busca?search_api_fulltext=edital",
    )
    call_re = re.compile(r"edital|chamamento|inovatec|chamada|subvencao|centelha", re.IGNORECASE)
    excl_re = re.compile(r"preg[aã]o|licita[cç][aã]o|dispensa|inexigibilidade|di[aá]rio oficial|noticias?|eventos?", re.IGNORECASE)

    cands: list[dict[str, str]] = []
    seen: set[str] = set()
    for ep in endpoints:
        res = safe_request_page(ep, use_browser_fallback=True)
        if not res.get("ok"):
            continue
        for lk in extract_candidate_links(res["html"], ep):
            if "ba.gov.br/secti" not in lk["href"].lower():
                continue
            if call_re.search(f"{lk['text']} {lk['href']}") and not excl_re.search(f"{lk['text']} {lk['href']}"):
                if lk["href"] not in seen:
                    seen.add(lk["href"])
                    cands.append(lk)

    records: list[dict[str, Any]] = []
    for lk in cands[:max_records]:
        det = safe_request_page(lk["href"], use_browser_fallback=True)
        if not det.get("ok"):
            continue
        ttl = extract_meta_title(det["html"]) or lk["text"]
        if excl_re.search(ttl):
            continue
        txt = extract_structured_page_text(det["html"])
        pdfs = extract_pdf_links(det["html"], det.get("final_url") or lk["href"])
        dl = extract_submission_deadline_strict(txt)
        val_fin = parse_money_text(txt, pais_origem="Brasil")
        for p_u in pdfs[:3]:
            if dl is not None and val_fin is not None and len(txt) >= 1200:
                break
            ptxt = extract_text_from_pdf_url(p_u, max_pages=10)
            if ptxt:
                if dl is None:
                    dl = extract_submission_deadline_strict(ptxt)
                if val_fin is None:
                    val_fin = parse_money_text(ptxt, pais_origem="Brasil")
                txt = f"{txt}\n\n{ptxt[:15000]}"
        records.append(make_base_record(
            id_registro=make_id("secti_bahia", det.get("final_url") or lk["href"], ttl),
            entidade="SECTI-BA",
            pais_origem="Brasil",
            titulo=ttl,
            descricao_resumida=extract_best_summary(txt, html_text=det["html"], title=ttl, max_chars=700) or txt[:700] or ttl,
            descricao_completa=txt[:4000],
            instituicao_financiadora="Secretaria de Ciência, Tecnologia e Inovação do Estado da Bahia",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
            link_origem="https://www.ba.gov.br/secti/",
            link_detalhe=det.get("final_url") or lk["href"],
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="pt",
            localidade="Bahia",
            texto_bruto=txt[:30000],
            fonte_oficial="secti_bahia",
        ))
    return {"records": records, "paginas": len(endpoints), "state": "sucesso" if records else "vazio_confirmado"}
