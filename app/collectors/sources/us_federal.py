"""Coletores dos EUA: Grants.gov, DOE (ASCR, Quantum Genesis, Genesis), NSF (OISE, QISE, CISE, NQNI), DARPA QBI, NASA SBIR e NEH."""
from __future__ import annotations

import html as html_lib
import re
import time
import xml.etree.ElementTree as ET
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    build_scrape_headers,
    extract_best_summary,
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


def _classify_darpa_instrument(
    titulo: str,
    texto: str = "",
    sol_num: str = "",
    notice_type: str = "",
) -> str:
    """Classifica instrumento DARPA entre SN/RFI, DO, RA e BAA/PA."""
    blob = f"{titulo} {sol_num} {notice_type} {texto[:2500]}"
    if re.search(
        r"\b(?:disruption\s+opportunit(?:y|ies)|darpa-pa-\d+)\b",
        blob,
        re.IGNORECASE,
    ):
        return "DO (Disruption Opportunity)"
    if re.search(
        r"\b(?:research\s+announcement|darpa-ra-\d+|young\s+faculty\s+award|\byfa\b)\b",
        blob,
        re.IGNORECASE,
    ):
        return "RA (Research Announcement)"
    if re.search(
        r"\b(?:special\s+notice|request\s+for\s+information|proposers?\s+day|future\s+announcement)\b|^\s*(?:rfi|sn)\s*:",
        f"{titulo} {notice_type} {texto[:800]}",
        re.IGNORECASE,
    ) and not re.search(r"\bsolicitation\b|\bbroad\s+agency\s+announcement\b", titulo, re.IGNORECASE):
        return "SN/RFI"
    if re.search(r"\bbroad\s+agency\s+announcement\b|\bbaa\b|darpa-baa", blob, re.IGNORECASE):
        return "BAA"
    return "PA / Solicitation"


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
                r = client.get(f"https://sam.gov/api/prod/opps/v2/opportunities/{opp_id}")
        if r.status_code != 200 or not r.content:
            return None
        js = r.json()
        d2 = js.get("data2") or {}
        sol = d2.get("solicitation") or {}
        dl = parse_date_safe(str(((sol.get("deadlines") or {}).get("response")) or "").split("T")[0])
        pub = parse_date_safe(str(js.get("postedDate") or d2.get("postedDate") or "").split("T")[0])
        descs = js.get("description") or []
        raw_desc = " ".join(str(d.get("body") or "") for d in descs if isinstance(d, dict))
        desc_full = normalize_ws(re.sub(r"<[^>]+>", " ", raw_desc))
        tit = normalize_ws(d2.get("title") or opp_id)
        sol_num = normalize_ws(d2.get("solicitationNumber") or js.get("solicitationNumber") or "")
        raw_type = js.get("type")
        notice_type = raw_type.get("value", "") if isinstance(raw_type, dict) else str(raw_type or "")

        pdf_links: list[str] = []
        att_texts: list[str] = []
        try:
            with httpx.Client(timeout=15.0) as client:
                r_res = client.get(f"https://sam.gov/api/prod/opps/v2/opportunities/{opp_id}/resources")
            if r_res.status_code == 200 and r_res.content:
                res_js = r_res.json()
                for grp in (res_js.get("_embedded") or {}).get("opportunityAttachmentList") or []:
                    for att in grp.get("attachments") or []:
                        if att.get("deletedFlag") == "1":
                            continue
                        rid = att.get("resourceId")
                        name = str(att.get("name") or "")
                        if rid and name.lower().endswith(".pdf"):
                            dl_u = f"https://sam.gov/api/prod/opps/v3/opportunities/resources/files/{rid}/download"
                            pdf_links.append(dl_u)
                            if len(att_texts) < 2:
                                ptxt = extract_text_from_pdf_url(dl_u, max_pages=12)
                                if ptxt:
                                    att_texts.append(ptxt[:15000])
        except Exception:
            pass

        combined_txt = "\n\n".join([t for t in [desc_full, *att_texts] if t])
        instr = _classify_darpa_instrument(tit, combined_txt, sol_num, notice_type)
        val_fin = parse_money_text(combined_txt, pais_origem="Estados Unidos")
        st = "encerrado" if (js.get("archived") or (dl and dl < status_today())) else "aberto"
        return {
            "titulo": tit,
            "solicitation_number": sol_num or None,
            "instrument": instr,
            "data_limite": dl.isoformat() if dl else None,
            "data_publicacao": pub.isoformat() if pub else None,
            "descricao": desc_full[:1000],
            "texto_completo": combined_txt[:30000],
            "valor_financiado": val_fin,
            "pdf_url": pdf_links[0] if pdf_links else None,
            "status": st,
            "url": sam_url,
        }
    except Exception:
        return None


def _search_sam_gov_darpa_quantum(limit: int = 10) -> list[str]:
    """Busca chamadas ativas DARPA quânticas no SAM.gov (priorizando DO e RA)."""
    urls: list[str] = []
    seen: set[str] = set()
    try:
        search_url = (
            "https://sam.gov/api/prod/sgs/v1/search/"
            "?index=opp&page=0&sort=-modifiedDate&size=20&mode=search&is_active=true"
            "&q=quantum&organization_id=100000181"
        )
        with httpx.Client(timeout=15.0) as client:
            r = client.get(search_url)
        if r.status_code != 200 or not r.content:
            return []
        for it in (r.json().get("_embedded") or {}).get("results") or []:
            oid = it.get("_id")
            if not oid:
                continue
            tit = normalize_ws(it.get("title") or "")
            if _classify_darpa_instrument(tit, "", str(it.get("solicitationNumber") or "")) == "SN/RFI":
                continue
            u = f"https://sam.gov/workspace/contract/opp/{oid}/view"
            if u not in seen:
                seen.add(u)
                urls.append(u)
            if len(urls) >= limit:
                break
    except Exception:
        pass
    return urls


def _fetch_nsf_rss(filter_regex: str, limit: int = 15) -> list[dict[str, str]]:
    for attempt in range(2):
        try:
            with httpx.Client(timeout=20.0) as client:
                r = client.get("https://www.nsf.gov/rss/rss_www_funding.xml", headers=build_scrape_headers())
            if r.status_code != 200 or not r.content:
                time.sleep(1.0)
                continue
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
            if attempt == 0:
                time.sleep(1.0)
    return []


def _parse_grants_num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if val > 0 else None
    s = re.sub(r"[^\d.]", "", str(val).strip())
    if not s:
        return None
    try:
        num = float(s)
        return num if num > 0 else None
    except ValueError:
        return None


def collect_grants_gov(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 25) -> dict[str, Any]:
    endpoints = (
        "https://api.grants.gov/api/common/opportunities/search",
        "https://simpler.grants.gov/api/opportunities/search",
        "https://simpler.grants.gov/api/v1/opportunities/search",
        "https://simpler.grants.gov/api/search",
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
    # 1) API oficial Grants.gov v1 (search2 + fetchOpportunity) — confiável e traz awardCeiling / synopsisDesc
    try:
        with httpx.Client(timeout=20.0) as client:
            rs2 = client.post(
                "https://api.grants.gov/v1/api/search2",
                json={"rows": min(25, max_records), "oppStatuses": "posted", "keyword": "public diplomacy"},
                headers={"Content-Type": "application/json", "User-Agent": build_scrape_headers()["User-Agent"]},
            )
            hits = ((rs2.json().get("data") or {}).get("oppHits") or []) if rs2.status_code == 200 and rs2.content else []
            for item in hits[:max_records]:
                oid = str(item.get("id") or item.get("number") or "").strip()
                tit = normalize_ws(html_lib.unescape(str(item.get("title") or oid)))
                if not tit:
                    continue
                dl = parse_date_safe(str(item.get("closeDate") or "").split("T")[0])
                pub = parse_date_safe(str(item.get("openDate") or "").split("T")[0])
                desc = tit
                val_fin: float | None = None
                pdf_u: str | None = None
                det_u = f"https://www.grants.gov/search-results-detail/{oid}" if oid.isdigit() else "https://simpler.grants.gov/search"
                if oid.isdigit():
                    try:
                        rd = client.post(
                            "https://api.grants.gov/v1/api/fetchOpportunity",
                            json={"opportunityId": int(oid)},
                            headers={"Content-Type": "application/json", "User-Agent": build_scrape_headers()["User-Agent"]},
                        )
                        if rd.status_code == 200 and rd.content:
                            opp_data = rd.json().get("data") or {}
                            syn = opp_data.get("synopsis") or {}
                            raw_syn = html_lib.unescape(re.sub(r"<[^>]+>", " ", str(syn.get("synopsisDesc") or "")))
                            if normalize_ws(raw_syn):
                                desc = normalize_ws(raw_syn)
                            val_fin = (
                                _parse_grants_num(syn.get("awardCeiling"))
                                or _parse_grants_num(syn.get("estimatedFunding"))
                                or _parse_grants_num(syn.get("awardFloor"))
                                or parse_money_text(desc, pais_origem="Estados Unidos")
                            )
                            for fld in (opp_data.get("synopsisAttachmentFolders") or []):
                                for att in (fld.get("synopsisAttachments") or []):
                                    fid = att.get("attachmentId")
                                    fn = str(att.get("fileName") or "")
                                    if fid and pdf_u is None and fn.lower().endswith(".pdf"):
                                        pdf_u = f"https://apply07.grants.gov/grantsws/rest/opportunity/att/download/{fid}"
                            if val_fin is None and pdf_u:
                                ptxt = extract_text_from_pdf_url(pdf_u, max_pages=10)
                                if ptxt:
                                    val_fin = parse_money_text(ptxt, pais_origem="Estados Unidos")
                    except Exception:
                        pass
                st = str(item.get("oppStatus") or "posted").lower()
                obs = "Grants.gov não informou teto financeiro (`awardCeiling`/`estimatedFunding`) nesta NOFO." if val_fin is None else None
                records.append(make_base_record(
                    id_registro=make_id("grants_gov", oid or tit),
                    entidade="Grants.gov",
                    pais_origem="Estados Unidos",
                    titulo=tit,
                    descricao_resumida=extract_best_summary(desc, title=tit, max_chars=600) or desc[:600],
                    descricao_completa=desc[:4000],
                    tipo_oportunidade="Fomento à pesquisa",
                    area_tematica="Public Diplomacy",
                    instituicao_financiadora=str(item.get("agency") or item.get("agencyCode") or "U.S. Department of State"),
                    valor_financiado=val_fin,
                    moeda="USD",
                    data_publicacao=pub.isoformat() if pub else None,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="encerrado" if ("archiv" in st or "clos" in st or (dl and dl < status_today())) else "aberto",
                    link_origem="https://www.grants.gov/search-grants",
                    link_detalhe=det_u,
                    link_documento_pdf=pdf_u,
                    observacoes=obs,
                    idioma="en",
                    fonte_oficial="grants_gov",
                ))
            if records:
                return {"records": records, "paginas": 1, "state": "sucesso"}
    except Exception:
        pass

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
                sum_obj = item.get("summary") if isinstance(item.get("summary"), dict) else {}
                dl = parse_date_safe(str(sum_obj.get("close_date") or item.get("close_date") or item.get("closing_date") or item.get("closeDate") or item.get("deadline") or "").split("T")[0])
                pub = parse_date_safe(str(sum_obj.get("post_date") or item.get("post_date") or item.get("posted_date") or item.get("open_date") or item.get("postedDate") or "").split("T")[0])
                det_u = f"https://simpler.grants.gov/opportunity/{oid}" if oid else "https://simpler.grants.gov/search"
                raw_desc = sum_obj.get("summary_description") or (item.get("summary") if isinstance(item.get("summary"), str) else "") or item.get("description") or item.get("opportunity_description") or tit
                desc = normalize_ws(html_lib.unescape(re.sub(r"<[^>]+>", " ", str(raw_desc))))
                val_fin = (
                    _parse_grants_num(sum_obj.get("award_ceiling"))
                    or _parse_grants_num(sum_obj.get("estimated_total_program_funding"))
                    or _parse_grants_num(item.get("award_ceiling"))
                    or parse_money_text(desc, pais_origem="Estados Unidos")
                )
                st = str(item.get("opportunity_status") or "aberto").lower()
                records.append(make_base_record(
                    id_registro=make_id("grants_gov", oid or tit),
                    entidade="Grants.gov",
                    pais_origem="Estados Unidos",
                    titulo=tit,
                    descricao_resumida=extract_best_summary(desc, title=tit, max_chars=600) or desc[:600],
                    descricao_completa=desc[:4000],
                    tipo_oportunidade="Fomento à pesquisa",
                    area_tematica="Public Diplomacy",
                    instituicao_financiadora=str(item.get("agency_name") or item.get("agency") or "U.S. Department of State"),
                    valor_financiado=val_fin,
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
            val_fin = parse_money_text(ctx_txt, pais_origem="Estados Unidos")
            pdf_txt = ""
            if val_fin is None or dl is None or len(ctx_txt) < 400:
                pdf_txt = extract_text_from_pdf_url(href, max_pages=22) or ""
                if dl is None and pdf_txt:
                    dl = extract_submission_deadline_strict(pdf_txt)
                if val_fin is None and pdf_txt:
                    val_fin = parse_money_text(pdf_txt, pais_origem="Estados Unidos")
            full_doe = f"{ctx_txt}\n\n{pdf_txt[:25000]}".strip() if pdf_txt else ctx_txt
            doe_tit = f"{foa_id} - {normalize_ws(a.get_text(' ', strip=True))}"[:250]
            records.append(make_base_record(
                id_registro=make_id("doe_ascr", foa_id),
                entidade="DOE ASCR",
                pais_origem="Estados Unidos",
                titulo=doe_tit,
                descricao_resumida=extract_best_summary(full_doe, title=doe_tit, max_chars=700) or ctx_txt[:700],
                descricao_completa=full_doe[:4000],
                texto_bruto=full_doe[:30000],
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


def _extract_nsf_summary(bun: dict[str, Any], fallback_title: str = "") -> str:
    best = extract_best_summary(
        bun.get("text") or "",
        html_text=bun.get("html") or "",
        title=bun.get("title") or fallback_title,
        max_chars=700,
    )
    if best and len(best) >= 55 and not re.search(r"PAPPG|Proposal\s*&\s*Award\s+Policies|Print\s+to\s+PDF", best, re.IGNORECASE):
        return best
    html = bun.get("html") or ""
    if html:
        soup = BeautifulSoup(html, "lxml")
        for sel in (".field-funding-synopsis", ".program__synopsis"):
            el = soup.select_one(sel)
            if el:
                txt = normalize_ws(re.sub(r"^\s*Synopsis\s*:?\s*", "", el.get_text(" ", strip=True), flags=re.IGNORECASE))
                if len(txt) >= 50:
                    return txt[:700]
        # DCLs ou páginas sem .program__synopsis: primeiro(s) parágrafo(s) substanciais fora do aviso PAPPG
        paras = []
        for p in soup.select("main p, article p, .field--name-body p"):
            pt = normalize_ws(p.get_text(" ", strip=True))
            if len(pt) < 55:
                continue
            if re.search(r"PAPPG|Proposal\s*&\s*Award\s+Policies|Print\s+to\s+PDF|research\s+security\s+policies|Active\s+funding\s+opportunity", pt, re.IGNORECASE):
                continue
            paras.append(pt)
            if len(" ".join(paras)) >= 650:
                break
        if paras:
            return " ".join(paras)[:700]
    raw_sum = normalize_ws(bun.get("summary") or "")
    if raw_sum and not re.search(r"PAPPG|Proposal\s*&\s*Award\s+Policies|Print\s+to\s+PDF", raw_sum, re.IGNORECASE):
        return raw_sum[:700]
    return (bun.get("title") or fallback_title)[:700]


def _build_nsf_record(
    *,
    source_id: str,
    entidade: str,
    instituicao: str,
    base_url: str,
    bun: dict[str, Any],
    modalidade: str | None = None,
    subtitulo: str | None = None,
    fallback_title: str = "",
    valor_override: float | None = None,
    deadline_override: str | None = None,
    fluxo_continuo: int = 0,
    status_override: str | None = None,
) -> dict[str, Any]:
    full_txt = bun.get("text") or ""
    dl = deadline_override if deadline_override is not None else bun.get("deadline")
    val = valor_override if valor_override is not None else parse_money_text(full_txt, pais_origem="Estados Unidos")
    obs = None
    if val is None:
        if re.search(r"dear\s+colleague\s+letter|\bdcl\b|supplement(?:al)?\s+funding", f"{bun.get('title','')} {full_txt[:2000]}", re.IGNORECASE):
            obs = "DCL / Suplementação NSF: financia acréscimos a projetos NSF vigentes sem teto global fixado na chamada."
        elif re.search(r"subject\s+to\s+(?:the\s+)?availability\s+of\s+funds", full_txt, re.IGNORECASE):
            obs = "Edital NSF sem teto financeiro fixado: o volume de recursos depende da disponibilidade orçamentária e qualidade das propostas."

    is_closed = bool(not dl and not fluxo_continuo and re.search(r"no\s+upcoming\s+due\s+dates|waiting\s+for\s+a\s+new\s+publication|archived", full_txt, re.IGNORECASE))
    status = status_override or ("encerrado" if is_closed else "aberto")
    return make_base_record(
        id_registro=make_id(source_id, bun["url"], bun["title"]),
        entidade=entidade,
        pais_origem="Estados Unidos",
        titulo=bun["title"],
        subtitulo=subtitulo,
        descricao_resumida=_extract_nsf_summary(bun, fallback_title=fallback_title),
        descricao_completa=full_txt[:4000] if full_txt else None,
        texto_bruto=full_txt[:35000] if full_txt else None,
        tipo_oportunidade="Fomento à pesquisa",
        modalidade=modalidade,
        instituicao_financiadora=instituicao,
        valor_financiado=val,
        moeda="USD",
        data_limite=dl,
        fluxo_continuo=fluxo_continuo,
        status_oportunidade=status,
        link_origem=base_url,
        link_detalhe=bun["url"],
        link_documento_pdf=bun["pdfs"][0] if bun.get("pdfs") else None,
        observacoes=obs,
        idioma="en",
        fonte_oficial=source_id,
    )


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
        bun = extract_detail_bundle(lk["href"], lk["text"], pais_origem="Estados Unidos")
        if not bun["ok"]:
            continue
        rec = _build_nsf_record(
            source_id="nsf_international",
            entidade="NSF OISE",
            instituicao="National Science Foundation - Office of International Science and Engineering",
            base_url=base_url,
            bun=bun,
            fallback_title=lk["text"],
        )
        if not is_not_a_call_row(rec):
            records.append(rec)
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_nsf_qise(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 5) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/opportunities/dcl-international-collaboration-supplements-quantum-information"
    bun = extract_detail_bundle(url, "NSF QISE International Collaboration Supplements", pais_origem="Estados Unidos")
    if not bun["ok"]:
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    is_fc = bun.get("deadline") is None and bool(re.search(r"supplement.*request|rolling|any time|continuous", bun["text"], re.IGNORECASE))
    rec = _build_nsf_record(
        source_id="nsf_qise",
        entidade="NSF QISE",
        instituicao="National Science Foundation",
        base_url=url,
        bun=bun,
        modalidade="supplement",
        fluxo_continuo=1 if is_fc else 0,
        status_override="aberto" if (is_fc or bun.get("deadline")) else "desconhecido",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}


def collect_nsf_cise(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20) -> dict[str, Any]:
    cands = _fetch_nsf_rss(r"\b(comput|ai|artificial intelligence|robot|software|cyber|hpc|informatics|cise|data|quantum|cloud)\b", limit=max_records)
    for page_u in (
        source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/find-by-directorate",
        "https://www.nsf.gov/cise",
        "https://www.nsf.gov/funding/opportunities",
    ):
        if len(cands) >= max_records:
            break
        res = safe_request_page_us(page_u, use_browser_fallback=True)
        if res.get("ok"):
            for lk in extract_candidate_links(res["html"], page_u):
                if re.search(r"nsf\.gov/funding/opportunities/[a-z0-9-]+", lk["href"]) and re.search(r"comput|ai|software|cyber|hpc|robot|data|inform|quantum", f"{lk['href']} {lk['text']}", re.IGNORECASE):
                    if all(c["href"] != lk["href"] for c in cands):
                        cands.append(lk)
    base_url = source_row.get("url_oportunidades") or "https://www.nsf.gov/funding/find-by-directorate"

    records: list[dict[str, Any]] = []
    for lk in cands[:max_records]:
        bun = extract_detail_bundle(lk["href"], lk["text"], use_browser_fallback=True, pais_origem="Estados Unidos")
        if not bun["ok"]:
            continue
        rec = _build_nsf_record(
            source_id="nsf_cise",
            entidade="NSF CISE",
            instituicao="National Science Foundation - CISE",
            base_url=base_url,
            bun=bun,
            fallback_title=lk["text"],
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
        bun = extract_detail_bundle(lk["href"], lk["text"], pais_origem="Estados Unidos", follow_subpages=True)
        if not bun["ok"]:
            continue
        full_doe = bun.get("text") or ""
        val_doe = bun.get("valor_financiado") or parse_money_text(full_doe, pais_origem="Estados Unidos")
        records.append(make_base_record(
            id_registro=make_id(source_id, bun["url"], bun["title"]),
            entidade=entidade,
            pais_origem="Estados Unidos",
            titulo=bun["title"],
            descricao_resumida=bun["summary"] or extract_best_summary(full_doe, html_text=bun.get("html") or "", title=bun["title"], max_chars=700) or bun["title"],
            descricao_completa=full_doe[:4000] if full_doe else None,
            texto_bruto=full_doe[:35000] if full_doe else None,
            tipo_oportunidade="Fomento à pesquisa",
            area_tematica=extra_area,
            instituicao_financiadora="U.S. Department of Energy",
            valor_financiado=val_doe,
            moeda="USD",
            data_limite=bun.get("deadline"),
            status_oportunidade="aberto" if bun.get("deadline") else "desconhecido",
            link_origem=url,
            link_detalhe=bun["url"],
            link_documento_pdf=bun["pdfs"][0] if bun.get("pdfs") else None,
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
    bun = extract_detail_bundle(url, "NSF National Quantum Nanotechnology Infrastructure (NQNI)", pais_origem="Estados Unidos")
    if not bun["ok"]:
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    evs = [e for e in extract_labeled_events(bun["text"]) if e.etapa == "submissao_fim"]
    dl = max(e.data for e in evs).isoformat() if evs else bun.get("deadline")
    val = parse_money_text(bun["text"], pais_origem="Estados Unidos")
    if (val is None or val < 1_000_000) and re.search(r"100M|100 million|\$100,000,000", bun["text"], re.IGNORECASE):
        val = 100_000_000.0
    rec = _build_nsf_record(
        source_id="nsf_nqni",
        entidade="NSF NQNI",
        instituicao="National Science Foundation",
        base_url=url,
        bun=bun,
        modalidade="infrastructure",
        subtitulo="nsf26-505",
        valor_override=val,
        deadline_override=dl,
        status_override="aberto" if dl else "desconhecido",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}


def collect_darpa_quantum_benchmarking(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 10) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://www.darpa.mil/research/programs/quantum-benchmarking-initiative"
    res = safe_request_page_us(base_url, use_browser_fallback=True)
    if not res.get("ok"):
        res = safe_request_page_us("https://www.darpa.mil/program/quantum-benchmarking-initiative", use_browser_fallback=True)

    sam_urls: list[str] = []
    seen_sam: set[str] = set()
    ttl = "DARPA Quantum Benchmarking Initiative"
    summary = ttl
    if res.get("ok"):
        ttl = extract_meta_title(res["html"]) or ttl
        summary = extract_page_summary(res["html"], max_chars=1200) or ttl
        for lk in extract_candidate_links(res["html"], base_url):
            if "sam.gov/" in lk["href"] and lk["href"] not in seen_sam:
                seen_sam.add(lk["href"])
                sam_urls.append(lk["href"])
    for su in _search_sam_gov_darpa_quantum(limit=max_records):
        if su not in seen_sam:
            seen_sam.add(su)
            sam_urls.append(su)

    if not res.get("ok") and not sam_urls:
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    records: list[dict[str, Any]] = []
    for su in sam_urls[: max_records * 2]:
        sam = _fetch_sam_gov_opportunity(su)
        if not sam:
            continue
        # Exclui avisos meramente informativos (Special Notice / RFI / Proposers Day / Workshops)
        if sam.get("instrument") == "SN/RFI":
            continue
        val_fin = sam.get("valor_financiado")
        instr = sam.get("instrument") or "PA / Solicitation"
        obs = None
        if val_fin is None and instr in {"BAA", "PA / Solicitation"}:
            obs = f"Instrumento DARPA ({instr}): orçamento/teto não fixado previamente no anúncio; depende da disponibilidade de fundos e qualidade das propostas."
        records.append(make_base_record(
            id_registro=make_id("darpa_qbi", sam["url"], sam["titulo"]),
            entidade="DARPA QBI",
            pais_origem="Estados Unidos",
            titulo=sam["titulo"],
            subtitulo=sam.get("solicitation_number"),
            descricao_resumida=sam["descricao"] or sam["titulo"],
            descricao_completa=(sam.get("texto_completo") or sam.get("descricao") or "")[:4000] or None,
            texto_bruto=sam.get("texto_completo") or sam.get("descricao") or None,
            tipo_oportunidade="Fomento à pesquisa",
            modalidade=instr,
            instituicao_financiadora="Defense Advanced Research Projects Agency (DARPA)",
            valor_financiado=val_fin,
            moeda="USD",
            data_publicacao=sam.get("data_publicacao"),
            data_limite=sam.get("data_limite"),
            status_oportunidade=sam["status"],
            link_origem=base_url,
            link_detalhe=sam["url"],
            link_documento_pdf=sam.get("pdf_url"),
            id_chamada=sam.get("solicitation_number"),
            observacoes=obs,
            idioma="en",
            fonte_oficial="darpa_quantum_benchmarking",
        ))
        if len(records) >= max_records:
            break

    if not records and res.get("ok"):
        txt = extract_structured_page_text(res["html"])
        dl = extract_submission_deadline_strict(txt)
        pdfs = extract_pdf_links(res["html"], base_url)
        instr = _classify_darpa_instrument(ttl, txt)
        if instr != "SN/RFI":
            records.append(make_base_record(
                id_registro=make_id("darpa_qbi", base_url, ttl),
                entidade="DARPA QBI",
                pais_origem="Estados Unidos",
                titulo=ttl,
                descricao_resumida=summary,
                descricao_completa=txt[:4000] if txt else None,
                texto_bruto=txt[:30000] if txt else None,
                tipo_oportunidade="Fomento à pesquisa",
                modalidade=instr,
                instituicao_financiadora="Defense Advanced Research Projects Agency (DARPA)",
                valor_financiado=parse_money_text(txt, pais_origem="Estados Unidos"),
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
                    descricao_resumida=extract_best_summary(sam.get("texto_completo") or sam["descricao"], title=sam["titulo"], max_chars=700) or sam["descricao"] or sam["titulo"],
                    descricao_completa=(sam.get("texto_completo") or sam["descricao"])[:4000],
                    texto_bruto=(sam.get("texto_completo") or "")[:30000] or None,
                    tipo_oportunidade="Fomento à pesquisa",
                    modalidade="SBIR/STTR",
                    instituicao_financiadora="NASA SBIR/STTR Program",
                    valor_financiado=sam.get("valor_financiado"),
                    moeda="USD",
                    data_publicacao=sam.get("data_publicacao"),
                    data_limite=sam.get("data_limite"),
                    status_oportunidade=sam["status"],
                    link_origem=base_url,
                    link_detalhe=sam["url"],
                    link_documento_pdf=sam.get("pdf_url"),
                    idioma="en",
                    fonte_oficial="nasa_sbir",
                ))
        else:
            bun = extract_detail_bundle(lk["href"], lk["text"], use_browser_fallback=True, pais_origem="Estados Unidos", follow_subpages=True)
            if not bun["ok"]:
                continue
            full_sbir = bun.get("text") or ""
            val_sbir = bun.get("valor_financiado") or parse_money_text(full_sbir, pais_origem="Estados Unidos")
            is_fc = "phase ii sequential" in bun["title"].lower() and bun.get("deadline") is None
            rec = make_base_record(
                id_registro=make_id("nasa_sbir", bun["url"], bun["title"]),
                entidade="NASA SBIR",
                pais_origem="Estados Unidos",
                titulo=bun["title"],
                descricao_resumida=bun["summary"] or extract_best_summary(full_sbir, title=bun["title"], max_chars=700) or bun["title"],
                descricao_completa=full_sbir[:4000] if full_sbir else None,
                texto_bruto=full_sbir[:30000] if full_sbir else None,
                tipo_oportunidade="Fomento à pesquisa",
                modalidade="SBIR/STTR",
                instituicao_financiadora="NASA SBIR/STTR Program",
                valor_financiado=val_sbir,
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
    full_txt = extract_structured_page_text(res["html"])
    summary = extract_best_summary(full_txt, html_text=res["html"], title=ttl, max_chars=700) or extract_page_summary(res["html"], max_chars=1200) or ttl
    dl = extract_submission_deadline_strict(full_txt)
    val_neh = parse_money_text(full_txt, pais_origem="Estados Unidos")
    rec = make_base_record(
        id_registro=make_id("neh", ttl, base_url),
        entidade="National Endowment for the Humanities",
        pais_origem="Estados Unidos",
        titulo=ttl,
        subtitulo="Grants & Fellowships Program",
        descricao_resumida=summary,
        descricao_completa=full_txt[:4000] if full_txt else None,
        texto_bruto=full_txt[:25000] if full_txt else None,
        tipo_oportunidade="Fomento à pesquisa",
        modalidade="subvenção",
        area_tematica="Humanidades e Inovação",
        palavras_chave=extract_keywords_simple(full_txt),
        instituicao_financiadora="NEH - National Endowment for the Humanities",
        valor_financiado=val_neh,
        moeda="USD",
        data_publicacao=status_today().isoformat(),
        data_limite=dl.isoformat() if dl else None,
        fluxo_continuo=1 if dl is None else 0,
        status_oportunidade="aberto" if (dl is None or dl >= status_today()) else "encerrado",
        campus="Geral / Multicampi",
        link_origem=base_url,
        link_detalhe=res.get("final_url") or base_url,
        idioma="en",
        fonte_oficial="neh",
    )
    return {"records": [rec], "paginas": 1, "state": "sucesso"}
