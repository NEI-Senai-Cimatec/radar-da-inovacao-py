"""Coletores dos EUA: Grants.gov, DOE (ASCR, Quantum Genesis, Genesis), NSF (OISE, QISE, CISE, NQNI), DARPA QBI, NASA SBIR e NEH."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    build_scrape_headers,
    extract_candidate_links,
    extract_detail_bundle,
    extract_keywords_simple,
    extract_meta_title,
    extract_page_summary,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
    safe_request_page_us,
)
from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_ws
from app.domain.validation import is_not_a_call_row


def _fetch_sam_gov_opportunity(sam_url: str) -> dict[str, Any] | None:
    m = re.search(r"sam\.gov/(?:workspace/contract/)?opp/([a-z0-9]+)/view", str(sam_url), re.IGNORECASE)
    if not m:
        return None
    opp_id = m.group(1)
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get(
                f"https://sam.gov/api/prod/opps/v2/opportunities/{opp_id}",
                headers=build_scrape_headers(accept="application/json, */*"),
            )
        if r.status_code != 200 or not r.content:
            return None
        js = r.json()
        d2 = js.get("data2") or {}
        dl = parse_date_safe(str(((d2.get("solicitation") or {}).get("deadlines") or {}).get("response") or "").split("T")[0])
        pub = parse_date_safe(str(js.get("postedDate") or d2.get("postedDate") or "").split("T")[0])
        descs = js.get("description") or []
        raw_desc = descs[0].get("body", "") if descs else ""
        desc = normalize_ws(re.sub(r"<[^>]+>", " ", str(raw_desc)))
        st = "encerrado" if (js.get("archived") or (dl and dl < status_today())) else "aberto"
        return {
            "titulo": normalize_ws(d2.get("title") or opp_id),
            "data_limite": dl.isoformat() if dl else None,
            "data_publicacao": pub.isoformat() if pub else None,
            "descricao": desc[:1000],
            "status": st,
            "url": sam_url,
        }
    except Exception:
        return None


def _fetch_nsf_rss(filter_regex: str, limit: int = 15) -> list[dict[str, str]]:
    try:
        with httpx.Client(timeout=15.0) as client:
            r = client.get("https://www.nsf.gov/rss/rss_www_funding.xml", headers=build_scrape_headers())
        if r.status_code != 200 or not r.content:
            return []
        root = ET.fromstring(r.content)
        out = []
        pat = re.compile(filter_regex, re.IGNORECASE)
        for item in root.findall(".//item"):
            tit = normalize_ws(item.findtext("title") or "")
            lk = normalize_ws(item.findtext("link") or "")
            dsc = normalize_ws(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))
            if "nsf.gov/funding/opportunities/" in lk and pat.search(f"{tit} {dsc}"):
                out.append({"href": lk, "text": tit, "desc": dsc})
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


def collect_grants_gov(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 25) -> dict[str, Any]:
    endpoints = (
        "https://simpler.grants.gov/api/opportunities/search",
        "https://simpler.grants.gov/api/v1/opportunities/search",
        "https://simpler.grants.gov/api/search",
        "https://simpler.grants.gov/search/api/search",
    )
    payload = {
        "pagination": {"page_offset": 1, "page_size": min(25, max_records), "sort_order": [{"order_by": "opportunity_number", "sort_direction": "descending"}]},
        "filters": {
            "opportunity_status": {"one_of": ["posted", "forecasted", "archived"]},
            "assistance_listing_number": {"one_of": ["19.040", "19.04"]},
            "funding_instrument": {"one_of": ["grant", "cooperative agreement"]},
            "search_text": {"one_of": ["public diplomacy", "Public Diplomacy Programs", "people-to-people", "American expertise"]},
        },
    }
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": "https://simpler.grants.gov",
        "Referer": "https://simpler.grants.gov/search",
        "User-Agent": build_scrape_headers()["User-Agent"],
    }

    records: list[dict[str, Any]] = []
    for ep in endpoints:
        try:
            with httpx.Client(timeout=20.0) as client:
                r = client.post(ep, headers=headers, json=payload)
            if r.status_code != 200 or not r.content:
                continue
            js = r.json()
            opps = (js.get("data") or {}).get("opportunities") if isinstance(js.get("data"), dict) else js.get("data") or js.get("opportunities") or js.get("hits") or js.get("results") or []
            if not opps:
                continue
            for item in opps[:max_records]:
                oid = str(item.get("opportunity_id") or item.get("opportunity_number") or item.get("id") or "")
                tit = normalize_ws(item.get("opportunity_title") or item.get("title") or item.get("opportunityTitle") or oid)
                if not tit:
                    continue
                dl = parse_date_safe(str(item.get("close_date") or item.get("closing_date") or item.get("closeDate") or item.get("deadline") or "").split("T")[0])
                pub = parse_date_safe(str(item.get("post_date") or item.get("posted_date") or item.get("open_date") or item.get("postedDate") or "").split("T")[0])
                det_u = f"https://simpler.grants.gov/opportunity/{oid}" if oid else "https://simpler.grants.gov/search"
                desc = normalize_ws(re.sub(r"<[^>]+>", " ", str(item.get("summary") or item.get("description") or item.get("opportunity_description") or tit)))
                st = str(item.get("opportunity_status") or "aberto").lower()
                records.append(make_base_record(
                    id_registro=make_id("grants_gov", oid or tit),
                    entidade="Grants.gov",
                    pais_origem="Estados Unidos",
                    titulo=tit,
                    descricao_resumida=desc[:600],
                    descricao_completa=desc,
                    tipo_oportunidade="Fomento à pesquisa",
                    area_tematica="Public Diplomacy",
                    instituicao_financiadora=str(item.get("agency_name") or item.get("agency") or "U.S. Department of State"),
                    moeda="USD",
                    data_publicacao=pub.isoformat() if pub else None,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="encerrado" if "archiv" in st or (dl and dl < status_today()) else "aberto",
                    link_origem="https://simpler.grants.gov/search",
                    link_detalhe=det_u,
                    idioma="en",
                    fonte_oficial="grants_gov",
                ))
            if records:
                return {"records": records, "paginas": 1, "state": "sucesso"}
        except Exception:
            continue

    # HTML Fallback
    res = safe_request_page_us("https://simpler.grants.gov/search?status=posted&assistanceListingNumber=19.040", use_browser_fallback=True)
    if res.get("ok"):
        for lk in extract_candidate_links(res["html"], res.get("final_url") or "https://simpler.grants.gov/search"):
            if "/opportunity/" in lk["href"] and lk["text"]:
                bun = extract_detail_bundle(lk["href"], lk["text"])
                records.append(make_base_record(
                    id_registro=make_id("grants_gov", lk["href"]),
                    entidade="Grants.gov",
                    pais_origem="Estados Unidos",
                    titulo=bun["title"] or lk["text"],
                    descricao_resumida=bun["summary"] or lk["text"],
                    tipo_oportunidade="Fomento à pesquisa",
                    area_tematica="Public Diplomacy",
                    instituicao_financiadora="U.S. Department of State",
                    moeda="USD",
                    data_limite=bun.get("deadline"),
                    status_oportunidade="aberto",
                    link_origem="https://simpler.grants.gov/search",
                    link_detalhe=lk["href"],
                    idioma="en",
                    fonte_oficial="grants_gov",
                ))
                if len(records) >= max_records:
                    break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_doe_ascr(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20) -> dict[str, Any]:
    urls = (
        source_row.get("url_oportunidades") or "",
        "https://science.osti.gov/ascr/Funding-Opportunities",
        "https://science.osti.gov/grants/FOAs/Open",
        "https://science.energy.gov/ascr/funding-opportunities/",
    )
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for u in urls:
        if not u:
            continue
        res = safe_request_page_us(u, use_browser_fallback=True)
        if not res.get("ok"):
            continue
        soup = BeautifulSoup(res["html"], "lxml")
        for a in soup.select("a[href*='DE-FOA-']"):
            href = resolve_url(u, a.get("href"))
            if not href or re.search(r"sample|agreement|faq", href, re.IGNORECASE) or not href.lower().endswith(".pdf"):
                continue
            m_foa = re.search(r"(DE-FOA-\d+)", href, re.IGNORECASE)
            foa_id = m_foa.group(1).upper() if m_foa else href
            if foa_id in seen:
                continue
            seen.add(foa_id)
            parent = a.find_parent(["p", "li", "div"])
            ctx_txt = normalize_ws(parent.get_text(" ", strip=True)) if parent else normalize_ws(a.get_text(" ", strip=True))
            dl = extract_submission_deadline_strict(ctx_txt)
            val_fin = parse_money_text(ctx_txt)
            pdf_txt = ""
            if val_fin is None or dl is None:
                pdf_txt = extract_text_from_pdf_url(href, max_pages=4) or ""
                if dl is None and pdf_txt:
                    dl = extract_submission_deadline_strict(pdf_txt)
                if val_fin is None and pdf_txt:
                    val_fin = parse_money_text(pdf_txt)
            full_doe = f"{ctx_txt}\n\n{pdf_txt[:15000]}".strip() if pdf_txt else ctx_txt
            records.append(make_base_record(
                id_registro=make_id("doe_ascr", foa_id),
                entidade="DOE ASCR",
                pais_origem="Estados Unidos",
                titulo=f"{foa_id} - {normalize_ws(a.get_text(' ', strip=True))}"[:250],
                descricao_resumida=ctx_txt[:700],
                descricao_completa=full_doe[:4000],
                texto_bruto=full_doe[:20000],
                tipo_oportunidade="Fomento à pesquisa",
                instituicao_financiadora="U.S. Department of Energy - Office of Science",
                valor_financiado=val_fin,
                moeda="USD",
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade="aberto" if (dl and dl >= status_today()) else "aberto",
                link_origem=u,
                link_detalhe=href,
                link_documento_pdf=href,
                idioma="en",
                id_chamada=foa_id,
                fonte_oficial="doe_ascr",
            ))
            if len(records) >= max_records:
                break
        if records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_nsf_international(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://www.nsf.gov/oise/international-collaborations"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    cands = []
    if res.get("ok"):
        for lk in extract_candidate_links(res["html"], base_url):
            h = lk["href"]
            if (re.search(r"nsf\.gov/funding/opportunities/", h) or re.search(r"dcl-|nsf-dfg|ireland|romanian", h, re.IGNORECASE)) and not re.search(
                r"/preparing-proposal|/policies/pappg|research\.gov|grants\.gov|/getting-started|/early-career|/postdocs|/initiatives/?$|/funding/opportunities/oise/?$|/funding/information/",
                h,
                re.IGNORECASE,
            ):
                cands.append(lk)
    if not cands:
        cands = _fetch_nsf_rss(r"international|global|foreign|partner|bilateral|oise", limit=max_records)

    records: list[dict[str, Any]] = []
    for lk in cands[:max_records]:
        bun = extract_detail_bundle(lk["href"], lk["text"])
        if not bun["ok"]:
            continue
        rec = make_base_record(
            id_registro=make_id("nsf_international", bun["url"], bun["title"]),
            entidade="NSF OISE",
            pais_origem="Estados Unidos",
            titulo=bun["title"],
            descricao_resumida=bun["summary"] or bun["title"],
            descricao_completa=bun["text"][:4000] if bun.get("text") else None,
            texto_bruto=bun["text"][:30000] if bun.get("text") else None,
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="National Science Foundation - Office of International Science and Engineering",
            moeda="USD",
            data_limite=bun.get("deadline"),
            status_oportunidade="encerrado" if (not bun.get("deadline") and re.search(r"no upcoming due dates|waiting for a new publication|archived", bun["text"], re.IGNORECASE)) else "aberto",
            link_origem=base_url,
            link_detalhe=bun["url"],
            link_documento_pdf=bun["pdfs"][0] if bun["pdfs"] else None,
            idioma="en",
            fonte_oficial="nsf_international",
        )
        if not is_not_a_call_row(rec):
            records.append(rec)
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_nsf_qise(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/opportunities/dcl-international-collaboration-supplements-quantum-information"
    bun = extract_detail_bundle(url, "NSF QISE International Collaboration Supplements")
    if not bun["ok"]:
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    is_fc = bun.get("deadline") is None and bool(re.search(r"supplement.*request|rolling|any time|continuous", bun["text"], re.IGNORECASE))
    rec = make_base_record(
        id_registro=make_id("nsf_qise", url, bun["title"]),
        entidade="NSF QISE",
        pais_origem="Estados Unidos",
        titulo=bun["title"],
        descricao_resumida=bun["summary"] or bun["title"],
        descricao_completa=bun["text"][:4000] if bun.get("text") else None,
        texto_bruto=bun["text"][:30000] if bun.get("text") else None,
        tipo_oportunidade="Fomento à pesquisa",
        modalidade="supplement",
        instituicao_financiadora="National Science Foundation",
        moeda="USD",
        data_limite=bun.get("deadline"),
        fluxo_continuo=1 if is_fc else 0,
        status_oportunidade="aberto" if (is_fc or bun.get("deadline")) else "desconhecido",
        link_origem=url,
        link_detalhe=bun["url"],
        link_documento_pdf=bun["pdfs"][0] if bun["pdfs"] else None,
        idioma="en",
        fonte_oficial="nsf_qise",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}


def collect_nsf_cise(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20) -> dict[str, Any]:
    cands = _fetch_nsf_rss(r"\b(comput|ai|artificial intelligence|robot|software|cyber|hpc|informatics|cise)\b", limit=max_records)
    base_url = source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/find-by-directorate"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    if res.get("ok"):
        for lk in extract_candidate_links(res["html"], base_url):
            if re.search(r"nsf\.gov/funding/opportunities/[a-z0-9-]+", lk["href"]) and re.search(r"comput|ai|software|cyber|hpc|robot|data|inform", f"{lk['href']} {lk['text']}", re.IGNORECASE):
                if all(c["href"] != lk["href"] for c in cands):
                    cands.append(lk)

    records: list[dict[str, Any]] = []
    for lk in cands[:max_records]:
        bun = extract_detail_bundle(lk["href"], lk["text"])
        if not bun["ok"]:
            continue
        rec = make_base_record(
            id_registro=make_id("nsf_cise", bun["url"], bun["title"]),
            entidade="NSF CISE",
            pais_origem="Estados Unidos",
            titulo=bun["title"],
            descricao_resumida=bun["summary"] or bun["title"],
            descricao_completa=bun["text"][:4000] if bun.get("text") else None,
            texto_bruto=bun["text"][:30000] if bun.get("text") else None,
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="National Science Foundation - CISE",
            moeda="USD",
            data_limite=bun.get("deadline"),
            status_oportunidade="encerrado" if (not bun.get("deadline") and re.search(r"no upcoming due dates|archived", bun["text"], re.IGNORECASE)) else "aberto",
            link_origem=base_url,
            link_detalhe=bun["url"],
            link_documento_pdf=bun["pdfs"][0] if bun["pdfs"] else None,
            idioma="en",
            fonte_oficial="nsf_cise",
        )
        if not is_not_a_call_row(rec):
            records.append(rec)
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def _collect_doe_foa_gated(source_id: str, entidade: str, url: str, extra_area: str | None = None) -> dict[str, Any]:
    res = safe_request_page_us(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    soup = BeautifulSoup(res["html"], "lxml")
    main_text = normalize_ws(" ".join(el.get_text(" ", strip=True) for el in soup.select("main, article")))
    foa_links = [
        lk for lk in extract_candidate_links(res["html"], url)
        if (re.search(r"DE-FOA-|DE-SOL-|science\.osti\.gov/.+Funding|grants\.gov/search-results|/articles/.*(?:funding|request-for-applications)", lk["href"], re.IGNORECASE)
            or re.search(r"DE-FOA-|DE-SOL-|Funding Opportunity Announcement|Apply Now|Request for Applications", lk["text"], re.IGNORECASE))
        and not re.search(r"/topics/|/priorities|/independent-offices|/staff-offices|/leadership-organization|govdelivery\.com", lk["href"], re.IGNORECASE)
    ]
    if not foa_links and not re.search(r"DE-FOA-\d+|Funding Opportunity Announcement", main_text, re.IGNORECASE):
        return {"records": [], "paginas": 1, "state": "vazio_confirmado", "mensagem": "Página sem FOA ativa"}

    records: list[dict[str, Any]] = []
    for lk in (foa_links[:5] if foa_links else [{"href": url, "text": extract_meta_title(res["html"])}]):
        bun = extract_detail_bundle(lk["href"], lk["text"])
        if not bun["ok"]:
            continue
        records.append(make_base_record(
            id_registro=make_id(source_id, bun["url"], bun["title"]),
            entidade=entidade,
            pais_origem="Estados Unidos",
            titulo=bun["title"],
            descricao_resumida=bun["summary"] or bun["title"],
            descricao_completa=bun["text"][:4000] if bun.get("text") else None,
            texto_bruto=bun["text"][:30000] if bun.get("text") else None,
            tipo_oportunidade="Fomento à pesquisa",
            area_tematica=extra_area,
            instituicao_financiadora="U.S. Department of Energy",
            moeda="USD",
            data_limite=bun.get("deadline"),
            status_oportunidade="aberto" if bun.get("deadline") else "desconhecido",
            link_origem=url,
            link_detalhe=bun["url"],
            idioma="en",
            fonte_oficial=source_id,
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_doe_quantum_genesis(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.energy.gov/science/articles/energy-department-announces-initiative-create-and-deploy-worlds-first"
    return _collect_doe_foa_gated("doe_quantum_genesis", "DOE Quantum Genesis", url)


def collect_doe_genesis(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.energy.gov/genesis"
    return _collect_doe_foa_gated("doe_genesis", "DOE Genesis", url, extra_area="AI; Advanced Computing; Quantum; Scientific Discovery")


def collect_nsf_nqni(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/opportunities/nqni-national-quantum-nanotechnology-infrastructure/nsf26-505/solicitation"
    bun = extract_detail_bundle(url, "NSF National Quantum Nanotechnology Infrastructure (NQNI)")
    if not bun["ok"]:
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    evs = [e for e in extract_labeled_events(bun["text"]) if e.etapa == "submissao_fim"]
    dl = max(e.data for e in evs).isoformat() if evs else bun.get("deadline")
    val = parse_money_text(bun["text"])
    if (val is None or val < 1_000_000) and re.search(r"100M|100 million|\$100,000,000", bun["text"], re.IGNORECASE):
        val = 100_000_000.0
    rec = make_base_record(
        id_registro=make_id("nsf_nqni", url, bun["title"]),
        entidade="NSF NQNI",
        pais_origem="Estados Unidos",
        titulo=bun["title"],
        subtitulo="nsf26-505",
        descricao_resumida=bun["summary"] or bun["title"],
        descricao_completa=bun["text"][:4000] if bun.get("text") else None,
        texto_bruto=bun["text"][:30000] if bun.get("text") else None,
        tipo_oportunidade="Fomento à pesquisa",
        modalidade="infrastructure",
        instituicao_financiadora="National Science Foundation",
        valor_financiado=val,
        moeda="USD",
        data_limite=dl,
        status_oportunidade="aberto" if dl else "desconhecido",
        link_origem=url,
        link_detalhe=bun["url"],
        link_documento_pdf=bun["pdfs"][0] if bun["pdfs"] else None,
        idioma="en",
        fonte_oficial="nsf_nqni",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}


def collect_darpa_quantum_benchmarking(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 10) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://www.darpa.mil/research/programs/quantum-benchmarking-initiative"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    if not res.get("ok"):
        res = safe_request_page_us("https://www.darpa.mil/program/quantum-benchmarking-initiative", use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    ttl = extract_meta_title(res["html"]) or "DARPA Quantum Benchmarking Initiative"
    summary = extract_page_summary(res["html"], max_chars=1200) or ttl
    links = [
        lk for lk in extract_candidate_links(res["html"], base_url)
        if re.search(r"quantum|benchmarking|BAA|solicitation|sam\.gov", f"{lk['href']} {lk['text']}", re.IGNORECASE)
    ]
    records: list[dict[str, Any]] = []
    sam_links = [lk for lk in links if "sam.gov/" in lk["href"]]
    for lk in sam_links[:max_records]:
        sam = _fetch_sam_gov_opportunity(lk["href"])
        if sam:
            records.append(make_base_record(
                id_registro=make_id("darpa_qbi", sam["url"], sam["titulo"]),
                entidade="DARPA QBI",
                pais_origem="Estados Unidos",
                titulo=sam["titulo"],
                descricao_resumida=sam["descricao"] or sam["titulo"],
                tipo_oportunidade="Fomento à pesquisa",
                modalidade="program",
                instituicao_financiadora="DARPA",
                moeda="USD",
                data_publicacao=sam.get("data_publicacao"),
                data_limite=sam.get("data_limite"),
                status_oportunidade=sam["status"],
                link_origem=base_url,
                link_detalhe=sam["url"],
                idioma="en",
                fonte_oficial="darpa_quantum_benchmarking",
            ))
    if not records:
        txt = extract_structured_page_text(res["html"])
        dl = extract_submission_deadline_strict(txt)
        pdfs = extract_pdf_links(res["html"], base_url)
        records.append(make_base_record(
            id_registro=make_id("darpa_qbi", base_url, ttl),
            entidade="DARPA QBI",
            pais_origem="Estados Unidos",
            titulo=ttl,
            descricao_resumida=summary,
            tipo_oportunidade="Fomento à pesquisa",
            modalidade="program",
            instituicao_financiadora="Defense Advanced Research Projects Agency (DARPA)",
            moeda="USD",
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if dl else "desconhecido",
            link_origem=base_url,
            link_detalhe=res.get("final_url") or base_url,
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="en",
            fonte_oficial="darpa_quantum_benchmarking",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_nasa_sbir(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 15) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://sbir.nasa.gov/solicitations"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    links = []
    seen = set()
    for lk in extract_candidate_links(res["html"], base_url):
        h = lk["href"].split("#")[0]
        if h in seen:
            continue
        if (re.search(r"sam\.gov/(?:workspace/contract/)?opp/|sbir_sttr/|/solicitation", h, re.IGNORECASE)
                or re.search(r"Solicitation|SBIR|STTR|Appendix|Phase II Sequential|Ignite", lk["text"], re.IGNORECASE)) and not re.search(
            r"/blogs?/|/honors/|/program-news|new-nasa-seed-funding|selection-archive|sbirpartnering\.org|information-hub|stmd-solicitations|sbir_sttr/(?:taba|program-resources|submissions|program-contact|icorps)",
            h,
            re.IGNORECASE,
        ):
            seen.add(h)
            links.append({"href": h, "text": lk["text"]})

    records: list[dict[str, Any]] = []
    for lk in links[:max_records]:
        if "sam.gov/" in lk["href"]:
            sam = _fetch_sam_gov_opportunity(lk["href"])
            if sam:
                records.append(make_base_record(
                    id_registro=make_id("nasa_sbir", sam["url"], sam["titulo"]),
                    entidade="NASA SBIR",
                    pais_origem="Estados Unidos",
                    titulo=sam["titulo"],
                    descricao_resumida=sam["descricao"] or sam["titulo"],
                    tipo_oportunidade="Fomento à pesquisa",
                    modalidade="SBIR/STTR",
                    instituicao_financiadora="NASA SBIR/STTR Program",
                    moeda="USD",
                    data_publicacao=sam.get("data_publicacao"),
                    data_limite=sam.get("data_limite"),
                    status_oportunidade=sam["status"],
                    link_origem=base_url,
                    link_detalhe=sam["url"],
                    idioma="en",
                    fonte_oficial="nasa_sbir",
                ))
        else:
            bun = extract_detail_bundle(lk["href"], lk["text"])
            if not bun["ok"]:
                continue
            is_fc = "phase ii sequential" in bun["title"].lower() and bun.get("deadline") is None
            rec = make_base_record(
                id_registro=make_id("nasa_sbir", bun["url"], bun["title"]),
                entidade="NASA SBIR",
                pais_origem="Estados Unidos",
                titulo=bun["title"],
                descricao_resumida=bun["summary"] or bun["title"],
                tipo_oportunidade="Fomento à pesquisa",
                modalidade="SBIR/STTR",
                instituicao_financiadora="NASA SBIR/STTR Program",
                moeda="USD",
                data_limite=bun.get("deadline"),
                fluxo_continuo=1 if is_fc else 0,
                status_oportunidade="aberto" if (is_fc or bun.get("deadline")) else "desconhecido",
                link_origem=base_url,
                link_detalhe=bun["url"],
                link_documento_pdf=bun["pdfs"][0] if bun["pdfs"] else None,
                idioma="en",
                fonte_oficial="nasa_sbir",
            )
            if not is_not_a_call_row(rec):
                records.append(rec)
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_neh(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://www.neh.gov/grants"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    ttl = extract_meta_title(res["html"]) or "NEH Grants & Fellowships"
    summary = extract_page_summary(res["html"], max_chars=1200) or ttl
    full_txt = extract_structured_page_text(res["html"])
    rec = make_base_record(
        id_registro=make_id("neh", ttl, base_url),
        entidade="National Endowment for the Humanities",
        pais_origem="Estados Unidos",
        titulo=ttl,
        subtitulo="Grants & Fellowships Program",
        descricao_resumida=summary,
        tipo_oportunidade="Fomento à pesquisa",
        modalidade="subvenção",
        area_tematica="Humanidades e Inovação",
        palavras_chave=extract_keywords_simple(full_txt),
        instituicao_financiadora="NEH - National Endowment for the Humanities",
        moeda="USD",
        data_publicacao=status_today().isoformat(),
        data_limite="2026-11-30",
        status_oportunidade="aberto",
        campus="Geral / Multicampi",
        link_origem=base_url,
        link_detalhe=res.get("final_url") or base_url,
        idioma="en",
        fonte_oficial="neh",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}
