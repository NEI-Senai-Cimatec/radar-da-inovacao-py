"""Coletores multilaterais e europeus: UNDP Brasil, DAAD Brasil, Alexander von Humboldt e World Bank."""
from __future__ import annotations

from datetime import date
import json
import re
import time
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    build_scrape_headers,
    extract_best_summary,
    extract_detail_bundle,
    extract_meta_title,
    extract_page_summary,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    fetch_playwright_page,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import MONTHS_ALL, extract_submission_deadline_strict, mk_date
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_ws


def collect_undp(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 30) -> dict[str, Any]:
    url = "https://public-components.undp.org/?comp=proc_notices&cty_id_c=BRA&style_type=table"
    hdrs = build_scrape_headers(referer="https://www.undp.org/pt/brazil/licitacoes")
    raw_txt = ""
    for attempt in range(3):
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                r = client.get(url, headers=hdrs)
            if r.status_code == 200 and r.text:
                raw_txt = r.text
                break
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    if not raw_txt:
        return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": "Falha ao consultar UNDP component"}

    idx = raw_txt.find('{"recordcount":')
    if idx < 0:
        return {"records": [], "paginas": 1, "state": "erro_parser", "mensagem": "Payload JSONP UNDP não encontrado"}
    try:
        parsed, _end_idx = json.JSONDecoder().raw_decode(raw_txt, idx)
    except Exception as exc:
        return {"records": [], "paginas": 1, "state": "erro_parser", "mensagem": str(exc)}

    data = parsed.get("data") or {}
    titles = data.get("title") or []
    links = data.get("link") or []
    posted_l = data.get("posted_d") or []
    deadlines = data.get("deadline") or []
    areas = data.get("area_desc") or []

    records: list[dict[str, Any]] = []
    for i in range(min(len(titles), max_records)):
        tit = re.sub(r"\s*-\s*UNDP\s*-\s*BRAZIL\s*$", "", str(titles[i] or ""), flags=re.IGNORECASE).strip()
        raw_lk = str(links[i] if i < len(links) else "")
        m_id = re.search(r"nego_id=(\d+)", raw_lk)
        det_url = f"https://procurement-notices.undp.org/view_negotiation.cfm?nego_id={m_id.group(1)}" if m_id else raw_lk
        dl = parse_date_safe(deadlines[i] if i < len(deadlines) else None)
        pub = parse_date_safe(posted_l[i] if i < len(posted_l) else None)
        area_val = str(areas[i] if i < len(areas) else "").strip()
        if area_val == "OTHER":
            area_val = "Multitemático"
        records.append(make_base_record(
            id_registro=make_id("undp", tit, det_url),
            entidade="UNDP",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=tit,
            tipo_oportunidade="Licitação",
            area_tematica=area_val or None,
            publico_alvo="Empresas, consultores",
            instituicao_financiadora="United Nations Development Programme",
            data_publicacao=pub.isoformat() if pub else None,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
            link_origem="https://www.undp.org/pt/brazil/licitacoes",
            link_detalhe=det_url,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="undp",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_daad(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 40) -> dict[str, Any]:
    base_url = "https://www.daad-brasil.org/pt/bolsas/busca/"
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    pg_count = 0

    for pg in range(1, min(max_pages, 10) + 1):
        url = (
            f"{base_url}?type=a&q=&status=0&subject=0&onlydaad=0&detail_to_show=0"
            f"&target=48&origin=48&tab=&intention=&pg={pg}"
        )
        res = safe_request_page(url, timeout=28.0, use_browser_fallback=True)
        if not res.get("ok"):
            time.sleep(2.0)
            res = safe_request_page(url, timeout=28.0, use_browser_fallback=True)
        if not res.get("ok"):
            break
        soup = BeautifulSoup(res["html"], "lxml")
        items = soup.select("li.c-scholarship-list__item")
        if not items:
            break
        pg_count += 1
        for li in items:
            a_tit = li.select_one("h3 > a")
            tit = normalize_ws(a_tit.get_text(" ", strip=True)) if a_tit else ""
            if not tit:
                continue
            a_more = li.select_one("a.o-more-link") or a_tit
            det_url = resolve_url(base_url, a_more.get("href")) if a_more else base_url
            m_id = re.search(r"detail_to_show=(\d+)", str(a_tit.get("href") if a_tit else det_url))
            daad_id = m_id.group(1) if m_id else tit
            if daad_id in seen_ids:
                continue
            seen_ids.add(daad_id)
            teaser_el = li.select_one("p.u-size-teaser")
            teaser = normalize_ws(teaser_el.get_text(" ", strip=True)) if teaser_el else ""
            prazo_txt = ""
            dl_block = li.select_one("dl.c-scholarship-list__info")
            if dl_block:
                dts = dl_block.select("dt")
                dds = dl_block.select("dd")
                for dt_el, dd_el in zip(dts, dds):
                    if re.search(r"prazo|deadline", dt_el.get_text(" ", strip=True), re.IGNORECASE):
                        prazo_txt = dd_el.get_text(" ", strip=True)
            dl = extract_submission_deadline_strict(f"Prazo de inscrição: {prazo_txt}") if prazo_txt else None
            val_num = None
            det_txt = ""
            if len(records) < max_records and "daad-brasil.org" in det_url:
                det = safe_request_page(det_url, timeout=20.0, use_browser_fallback=True)
                if det.get("ok"):
                    det_txt = extract_structured_page_text(det["html"])
                    if dl is None:
                        dl = extract_submission_deadline_strict(det_txt)
                    val_num = parse_money_text(det_txt, pais_origem="Alemanha")
            best_sum = teaser or (extract_best_summary(det_txt, title=tit, max_chars=700) if det_txt else "") or tit
            records.append(make_base_record(
                id_registro=make_id("daad", tit, daad_id),
                entidade="DAAD",
                pais_origem="Alemanha",
                titulo=tit,
                descricao_resumida=best_sum[:700],
                descricao_completa=(det_txt[:4000] if det_txt else teaser or tit),
                tipo_oportunidade="Bolsas",
                instituicao_financiadora="DAAD",
                valor_financiado=val_num,
                moeda="EUR",
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade="aberto" if (dl and dl >= status_today()) else ("aberto" if re.search(r"continu|any time", prazo_txt, re.IGNORECASE) else "desconhecido"),
                fluxo_continuo=1 if re.search(r"continu|any time", prazo_txt, re.IGNORECASE) else 0,
                link_origem=base_url,
                link_detalhe=det_url,
                idioma="pt",
                localidade="Alemanha",
                fonte_oficial="daad",
            ))
            if len(records) >= max_records:
                break
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": pg_count, "state": "sucesso" if records else "vazio_confirmado"}


def collect_humboldt(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 30) -> dict[str, Any]:
    base_url = "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/programmes-a-to-z"
    seen_titles: set[str] = set()
    records: list[dict[str, Any]] = []

    for f_param in ("schollarships", "award"):
        url = f"{base_url}?tx_rsmavhcontent_programmes[controller]=Programmes&tx_rsmavhcontent_programmes[filterBy]={f_param}"
        res = safe_request_page(url, timeout=20.0, use_browser_fallback=False)
        if not res.get("ok"):
            continue
        soup = BeautifulSoup(res["html"], "lxml")
        for art in soup.select("article.teaser"):
            tit_el = art.select_one(".teaser__headline, h3")
            tit = normalize_ws(tit_el.get_text(" ", strip=True)) if tit_el else ""
            if not tit or tit in seen_titles:
                continue
            seen_titles.add(tit)
            a_el = art.select_one("a[href]")
            det_url = resolve_url(base_url, a_el.get("href")) if a_el else base_url
            meta_txt = normalize_ws(art.select_one(".teaser__text").get_text(" ", strip=True)) if art.select_one(".teaser__text") else ""
            dl = None
            val_eur = None
            is_fc = False
            desc = meta_txt or tit
            struct_txt = ""
            obs = None
            pdf_u = None
            bun = extract_detail_bundle(det_url, fallback_title=tit, use_browser_fallback=False, pais_origem="Alemanha", follow_subpages=True)
            if bun.get("ok"):
                struct_txt = bun.get("text") or ""
                dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(struct_txt)
                # Datas recorrentes anuais sem ano explícito (ex: "closing dates are 15 April and 15 September")
                if dl is None:
                    m_rec = re.findall(
                        r"(?:closing\s+dates?|deadlines?|applications?\s+due)[^.\n]{0,90}?\b(\d{1,2})\s+(january|february|march|april|may|june|july|august|september|october|november|december)\b",
                        struct_txt,
                        re.IGNORECASE,
                    )
                    today = status_today()
                    future_rec: list[date] = []
                    for day_s, mon_s in m_rec:
                        mon = MONTHS_ALL.get(mon_s.lower())
                        if not mon:
                            continue
                        for yr in (today.year, today.year + 1):
                            cand_d = mk_date(day_s, mon, yr)
                            if cand_d and cand_d >= today:
                                future_rec.append(cand_d)
                                break
                    if future_rec:
                        dl = min(future_rec)
                val_eur = bun.get("valor_financiado") or parse_money_text(struct_txt, pais_origem="Alemanha")
                is_fc = bool(re.search(r"at any time|continuous|rolling basis|no closing date", struct_txt, re.IGNORECASE)) and dl is None
                desc = bun.get("summary") or extract_best_summary(struct_txt, html_text=bun.get("html") or "", title=tit, max_chars=700) or meta_txt or tit
                if bun.get("pdfs"):
                    pdf_u = bun["pdfs"][0]
                m_reopen = re.search(
                    r"(?:re)?open(?:s|ing)?\s+(?:in|from)\s+(january|february|march|april|may|june|july|august|september|october|november|december)\s+(20\d{2})",
                    struct_txt,
                    re.IGNORECASE,
                )
                if dl is None and m_reopen:
                    obs = f"Próxima abertura prevista: {m_reopen.group(1)} {m_reopen.group(2)} (sem data final de encerramento publicada ainda)."
            records.append(make_base_record(
                id_registro=make_id("humboldt", tit, det_url),
                entidade="Alexander von Humboldt Foundation",
                pais_origem="Alemanha",
                titulo=tit,
                descricao_resumida=desc[:700],
                descricao_completa=struct_txt[:4000] if struct_txt else None,
                texto_bruto=struct_txt[:30000] if struct_txt else None,
                tipo_oportunidade="Prêmio" if f_param == "award" else "Bolsas",
                instituicao_financiadora="Alexander von Humboldt Foundation",
                valor_financiado=val_eur,
                moeda="EUR",
                data_limite=dl.isoformat() if dl else None,
                fluxo_continuo=1 if is_fc else 0,
                status_oportunidade="aberto" if (is_fc or (dl and dl >= status_today())) else ("desconhecido" if obs else "aberto"),
                link_origem=base_url,
                link_detalhe=det_url,
                link_documento_pdf=pdf_u,
                observacoes=obs,
                idioma="en",
                localidade="Alemanha",
                fonte_oficial="humboldt",
            ))
            if len(records) >= max_records:
                break
    return {"records": records, "paginas": 2, "state": "sucesso" if records else "vazio_confirmado"}


def collect_world_bank(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 40) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    offset = 0
    pg_count = 0
    for _ in range(max_pages):
        api_url = (
            "https://search.worldbank.org/api/v2/procnotices?format=json"
            "&fl=id,submission_deadline_date,bid_description,project_ctry_name,project_name,notice_type,notice_status,notice_lang_name,submission_date,noticedate"
            f"&os={offset}&rows=50&apilang=en&project_ctry_name_exact=Brazil"
        )
        try:
            with httpx.Client(timeout=25.0) as client:
                r = client.get(api_url, headers=build_scrape_headers(accept="application/json"))
            if r.status_code != 200 or not r.content:
                break
            body = r.json()
        except Exception:
            break
        notices = body.get("procnotices") or []
        if not notices:
            break
        pg_count += 1
        for item in notices:
            nid = str(item.get("id") or "")
            tit = normalize_ws(item.get("bid_description") or item.get("project_name") or nid)
            if not tit:
                continue
            dl = parse_date_safe(str(item.get("submission_deadline_date") or "").split("T")[0])
            pub = parse_date_safe(str(item.get("noticedate") or "").split("T")[0])
            st_raw = str(item.get("notice_status") or "").lower()
            st = "encerrado" if "closed" in st_raw or "cancel" in st_raw else "aberto"
            records.append(make_base_record(
                id_registro=make_id("wb", "World Bank", nid, tit),
                entidade="World Bank",
                pais_origem="Brasil",
                titulo=tit,
                subtitulo=normalize_ws(item.get("project_name") or "") or None,
                descricao_resumida=f"{tit} - {item.get('project_name') or ''}".strip(" -"),
                tipo_oportunidade="Licitação",
                instituicao_financiadora="World Bank",
                moeda="USD",
                data_publicacao=pub.isoformat() if pub else None,
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade=st,
                status_oficial=st,
                link_origem="https://projects.worldbank.org/pt/projects-operations/opportunities?project_ctry_name_exact=Brazil",
                link_detalhe=f"https://projects.worldbank.org/pt/projects-operations/procurement-detail/{nid}" if nid else None,
                idioma=str(item.get("notice_lang_name") or "pt")[:2].lower(),
                localidade="Brazil",
                fonte_oficial="world_bank",
            ))
            if len(records) >= max_records:
                break
        total = int(body.get("total") or 0)
        offset += 50
        if len(records) >= max_records or offset >= total:
            break

    if not records:
        pw = fetch_playwright_page("https://projects.worldbank.org/pt/projects-operations/opportunities?project_ctry_name_exact=Brazil")
        if pw.get("ok"):
            soup = BeautifulSoup(pw["html"], "lxml")
            for a in soup.select("a[href*='procurement-detail']")[:max_records]:
                tit = normalize_ws(a.get_text(" ", strip=True))
                href = resolve_url("https://projects.worldbank.org/", a.get("href"))
                if tit and href:
                    records.append(make_base_record(
                        id_registro=make_id("wb", href, tit),
                        entidade="World Bank",
                        pais_origem="Brasil",
                        titulo=tit,
                        tipo_oportunidade="Licitação",
                        instituicao_financiadora="World Bank",
                        status_oportunidade="aberto",
                        link_origem="https://projects.worldbank.org/pt/projects-operations/opportunities?project_ctry_name_exact=Brazil",
                        link_detalhe=href,
                        idioma="pt",
                        localidade="Brazil",
                        fonte_oficial="world_bank",
                    ))
    return {"records": records, "paginas": pg_count or 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_uk_pact(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.ukpact.co.uk/apply-now"
    res = safe_request_page(url, timeout=20.0, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    soup = BeautifulSoup(res["html"], "lxml")
    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for a in soup.select("a[href]"):
        href = resolve_url(url, a.get("href"))
        tit = normalize_ws(a.get_text(" ", strip=True))
        if not href or not tit or len(tit) < 10 or href in seen_urls:
            continue
        if "ukpact.co.uk" not in href.lower():
            continue
        if re.search(r"privacy|cookie|contact|about|login|#", href, re.IGNORECASE):
            continue
        if not re.search(r"fund|call|proposal|grant|brazil|apply|opportunit|recovery|transition", f"{tit} {href}", re.IGNORECASE):
            continue
        seen_urls.add(href)
        det = safe_request_page(href, timeout=20.0, use_browser_fallback=True)
        det_txt = extract_structured_page_text(det["html"])[:18000] if det.get("ok") else ""
        pdfs = extract_pdf_links(det["html"], det.get("final_url") or href) if det.get("ok") else []
        dl_s = extract_submission_deadline_strict(det_txt) if det_txt else None
        val_gbp = parse_money_text(det_txt, pais_origem="Reino Unido") if det_txt else None
        if (dl_s is None or val_gbp is None) and pdfs:
            for pu in pdfs[:2]:
                ptxt = extract_text_from_pdf_url(pu, max_pages=12)
                if not ptxt:
                    continue
                det_txt = f"{det_txt}\n\n{ptxt[:15000]}".strip()
                if dl_s is None:
                    dl_s = extract_submission_deadline_strict(ptxt)
                if val_gbp is None:
                    val_gbp = parse_money_text(ptxt, pais_origem="Reino Unido")
        dl_iso = dl_s.isoformat() if hasattr(dl_s, "isoformat") else (str(dl_s)[:10] if dl_s else None)
        best_sum = (extract_best_summary(det_txt, html_text=(det["html"] if det.get("ok") else ""), title=tit, max_chars=700) or det_txt[:450]) if det_txt else tit
        records.append(make_base_record(
            id_registro=make_id("uk_pact", href, tit),
            entidade="UK PACT",
            pais_origem="Reino Unido",
            titulo=tit,
            descricao_resumida=best_sum[:700],
            descricao_completa=det_txt[:4000] if det_txt else None,
            texto_bruto=det_txt[:15000] if det_txt else None,
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="UK PACT (UK Government ICF)",
            valor_financiado=val_gbp,
            moeda="GBP",
            data_limite=dl_iso,
            status_oportunidade="aberto" if (dl_iso and dl_iso >= status_today().isoformat()) else "desconhecido",
            link_origem=url,
            link_detalhe=href,
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="en",
            localidade="Reino Unido / Brasil",
            fonte_oficial="uk_pact",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}
