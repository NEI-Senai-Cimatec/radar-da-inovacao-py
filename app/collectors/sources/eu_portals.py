"""Coletores europeus: Horizon Europe, ERC, EU Quantum e ESA Space Solutions."""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.collectors.transport import (
    eu_api_request,
    extract_candidate_links,
    extract_meta_title,
    extract_page_summary,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    get_eu_api_base_url,
    make_base_record,
    make_id,
    parse_money_text,
    safe_request_page,
)
from app.domain.schedule import extract_submission_deadline_strict
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_text, normalize_ws

HEU_QUERY = '{"bool":{"must":[{"terms":{"frameworkProgramme":["43108390"]}}]}}'

HEU_TERMS = (
    "HORIZON-EIC-2026-PRIZE", "HORIZON-EIC-2026-ACCELERATOR", "HORIZON-EIC-2026-PATHFINDER",
    "HORIZON-MSCA-2026-PF", "HORIZON-MSCA-2026-DN", "HORIZON-MSCA-2026-POSTDOC",
    "HORIZON-MSCA-2026-DOCTORAL", "HORIZON-WIDERA-ERC-POC", "HORIZON-WIDERA-ERC-ADG",
    "HORIZON-WIDERA-TWINNING", "HORIZON-WIDERA-2026-NCP", "HORIZON-WIDERA-2026-COFUND",
    "HORIZON-CL3-2026", "HORIZON-CL5-2026", "HORIZON-CL2-2026",
    "HORIZON-CL4-2026-HUMAN", "HORIZON-CL5-2026-ENERGY", "HORIZON-CL5-2026-CLIMATE",
    "HORIZON-CL2-2026-CULTURE", "HORIZON-CL3-2026-SECURITY", "HORIZON-EURATOM-2026",
)

QUANTUM_TERMS = (
    "HORIZON-JU-EUROHPC-2026", "HORIZON-JU-SNS-2022", "HORIZON-CL4-2026-HUMAN",
    "quantum", "quantum computing", "quantum communication", "quantum sensors", "quantum technology",
)


def _first_val(val: Any) -> str:
    if isinstance(val, list):
        return str(val[0]) if val else ""
    return "" if val is None else str(val)


def _all_vals(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(v) for v in val if v is not None]
    return [str(val)] if val is not None else []


def _parse_eu_deadline(val: Any) -> str | None:
    vals = _all_vals(val)
    parsed: list[date] = []
    today = status_today()
    for raw in vals:
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"\d{12,14}", s):
            dt = datetime.fromtimestamp(int(s) / 1000.0, tz=timezone.utc).date()
            parsed.append(dt)
        else:
            d = parse_date_safe(s.split("T")[0])
            if d:
                parsed.append(d)
    if not parsed:
        return None
    future = sorted(d for d in parsed if d >= today)
    return (future[0] if future else max(parsed)).isoformat()


def _extract_topic_id(md: dict[str, Any], link: str) -> str:
    cand = _first_val(md.get("identifier")).strip()
    if cand:
        return cand
    if link:
        seg = link.split("?")[0].split("#")[0].rstrip("/").split("/")[-1]
        seg = re.sub(r"\.json$", "", seg, flags=re.IGNORECASE)
        if seg:
            return seg
    return _first_val(md.get("callIdentifier")).strip()


def _clean_eu_portal_url(url: str, topic_id: str) -> str:
    u = str(url or "").strip()
    if topic_id and (not u or u.endswith(".json") or "topic-details/" not in u):
        return f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{topic_id.lower()}"
    return u or "https://ec.europa.eu/info/funding-tenders/opportunities/portal/"


def _extract_budget_from_map(parsed: Any) -> float | None:
    if not isinstance(parsed, dict):
        return None
    topic_map = parsed.get("budgetTopicActionMap") or {}
    if not isinstance(topic_map, dict):
        return None
    best_val: float | None = None
    for act_val in topic_map.values():
        entries = act_val if isinstance(act_val, list) else ([act_val] if isinstance(act_val, dict) else [])
        for act in entries:
            if not isinstance(act, dict):
                continue
            ym = act.get("budgetYearMap") or {}
            if isinstance(ym, dict):
                for v in ym.values():
                    try:
                        num = float(v)
                        if num > 0 and (best_val is None or num > best_val):
                            best_val = num
                    except (TypeError, ValueError):
                        pass
            for k in ("maxContribution", "minContribution", "totalBudget"):
                try:
                    num = float(act.get(k) or 0)
                    if num > 0 and (best_val is None or num > best_val):
                        best_val = num
                except (TypeError, ValueError):
                    pass
    return best_val


def _parse_eu_budget(md: dict[str, Any]) -> float | None:
    raw = _first_val(md.get("budgetOverview"))
    if not raw:
        return None
    try:
        return _extract_budget_from_map(json.loads(raw))
    except Exception:
        return None


def _enrich_topic_details(slug: str) -> tuple[str | None, bool, str | None, float | None, str]:
    if not slug:
        return None, False, None, None, ""
    url = f"https://ec.europa.eu/info/funding-tenders/opportunities/data/topicDetails/{slug.lower()}.json"
    try:
        with httpx.Client(timeout=15.0) as client:
            r = client.get(url, headers={"Accept": "application/json, */*"})
        if r.status_code != 200 or not r.content:
            return None, False, None, None, ""
        js = r.json()
        td = js.get("TopicDetails") or js
        actions = td.get("actions") or []
        deadlines: list[date] = []
        is_fc = False
        st = None
        for act in actions:
            for d_raw in (act.get("deadlineDates") or []):
                d_str = _parse_eu_deadline(d_raw)
                if d_str:
                    dp = parse_date_safe(d_str)
                    if dp:
                        deadlines.append(dp)
            dm = str(act.get("deadlineModel") or "").lower()
            if "continuous" in dm:
                is_fc = True
            s_desc = str((act.get("status") or {}).get("description") or "").lower()
            if "open" in s_desc:
                st = "aberto"
            elif "forthcoming" in s_desc and st != "aberto":
                st = "em_breve"
            elif "closed" in s_desc and st is None:
                st = "encerrado"
        today = status_today()
        dl = None
        if deadlines:
            fut = sorted(d for d in deadlines if d >= today)
            dl = (fut[0] if fut else max(deadlines)).isoformat()
        budget = _extract_budget_from_map(td.get("budgetOverviewJSONItem"))
        td_desc_raw = re.sub(r"<[^>]+>", " ", str(td.get("description") or ""))
        td_desc = normalize_ws(td_desc_raw.replace("&amp;", "&").replace("&nbsp;", " "))
        return dl, is_fc, st, budget, td_desc
    except Exception:
        return None, False, None, None, ""


def _run_eu_portal_query(
    source_id: str,
    terms: tuple[str, ...],
    entidade: str,
    instituicao: str,
    link_origem: str,
    require_erc_division: bool = False,
    max_records: int = 100,
    area_override: str | None = None,
) -> list[dict[str, Any]]:
    base = get_eu_api_base_url()
    seen_calls: dict[str, dict[str, Any]] = {}

    for term in terms:
        url = f"{base}/search?apiKey=SEDIA&text={httpx.QueryParams({'t': term})['t']}&pageNumber=1&pageSize=100&sortBy=es_SortDate&orderBy=DESC"
        data = eu_api_request(url, HEU_QUERY)
        items = (data or {}).get("results") or []
        for item in items:
            md = item.get("metadata") or {}
            if "SEDIA" not in _all_vals(md.get("DATASOURCE")):
                continue
            if not any("43108390" in v for v in _all_vals(md.get("frameworkProgramme"))):
                continue
            if any("31094503" in v for v in _all_vals(md.get("status"))):
                continue
            if require_erc_division and not any("43108406" in v for v in _all_vals(md.get("programmeDivision"))):
                continue
            call_id = _first_val(md.get("callIdentifier")).strip()
            titulo_cand = _first_val(md.get("title") or md.get("callTitle") or item.get("title") or item.get("summary")).strip()
            key = call_id or f"ref_{titulo_cand[:60]}"
            if not key:
                continue
            prev = seen_calls.get(key)
            if prev is None or (not prev.get("_ascii_title") and titulo_cand.isascii()):
                seen_calls[key] = {"item": item, "md": md, "call_id": call_id, "_ascii_title": titulo_cand.isascii()}
        if len(seen_calls) >= max_records * 3:
            break
        time.sleep(0.3)

    records: list[dict[str, Any]] = []
    for entry in list(seen_calls.values())[:max_records]:
        item = entry["item"]
        md = entry["md"]
        call_id = entry["call_id"]
        topic_id = _extract_topic_id(md, _first_val(md.get("esST_URL")) or str(item.get("url") or ""))
        titulo = _first_val(md.get("title") or md.get("callTitle") or item.get("title") or item.get("summary") or topic_id or call_id).strip()
        raw_desc = html_lib.unescape(re.sub(r"<[^>]+>", " ", _first_val(md.get("descriptionByte"))))
        desc = normalize_ws(raw_desc)
        start_s = _first_val(md.get("startDate")).split("T")[0]
        dl = _parse_eu_deadline(md.get("deadlineDate") or md.get("deadlineDatesLong") or md.get("deadlineDates"))
        is_fc = False
        st_code = " ".join(_all_vals(md.get("status"))).lower()
        status = "aberto" if ("31094501" in st_code or "open" in st_code) else (
            "em_breve" if ("31094502" in st_code or "forthcoming" in st_code) else (
                "encerrado" if ("31094503" in st_code or "closed" in st_code) else "desconhecido"
            )
        )
        budget = _parse_eu_budget(md)
        if (not dl or not budget or not desc) and topic_id:
            dl_td, fc_td, st_td, budget_td, desc_td = _enrich_topic_details(topic_id)
            if not dl and dl_td:
                dl = dl_td
            is_fc = is_fc or fc_td
            if st_td and status == "desconhecido":
                status = st_td
            if not budget and budget_td:
                budget = budget_td
            if desc_td and len(desc_td) > len(desc):
                desc = html_lib.unescape(desc_td)
        if (not dl and not budget) and (not desc or len(desc.strip()) < 25 or normalize_text(desc) == normalize_text(titulo)):
            continue
        if (not dl and not desc) and re.search(r"-(?:2021|2022|2023|2024)-", f"{titulo} {topic_id} {call_id}"):
            continue
        det_url = _clean_eu_portal_url(_first_val(md.get("esST_URL")) or str(item.get("url") or ""), topic_id)
        records.append(make_base_record(
            id_registro=make_id(source_id if source_id != "horizon_europe" else "heu", call_id or topic_id or titulo),
            entidade=entidade,
            pais_origem="União Europeia",
            titulo=titulo,
            subtitulo=topic_id or call_id or None,
            descricao_resumida=(desc[:500] if desc else titulo),
            descricao_completa=desc or titulo,
            tipo_oportunidade=_first_val(md.get("typesOfAction")) or "Fomento à pesquisa",
            area_tematica=area_override or _first_val(md.get("esST_programAbbreviation")) or None,
            palavras_chave=f"quantum; {call_id}".strip("; ") if source_id == "quantum" else (call_id or None),
            instituicao_financiadora=instituicao,
            valor_financiado=budget,
            moeda="EUR" if budget else "EUR",
            data_publicacao=start_s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_s) else None,
            data_abertura=start_s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_s) else None,
            data_limite=dl,
            status_oportunidade=status,
            status_oficial=status,
            fluxo_continuo=1 if is_fc else 0,
            link_origem=link_origem,
            link_detalhe=det_url,
            idioma="en",
            localidade="União Europeia",
            fonte_oficial=source_id,
            id_chamada=call_id or topic_id or None,
        ))
    return records


def collect_horizon_europe(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 100) -> dict[str, Any]:
    recs = _run_eu_portal_query(
        "horizon_europe", HEU_TERMS, "Horizon Europe", "European Commission",
        "https://ec.europa.eu/info/funding-tenders/opportunities/portal/", max_records=max_records,
    )
    return {"records": recs, "paginas": len(HEU_TERMS), "state": "sucesso" if recs else "vazio_confirmado"}


def collect_erc(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 100) -> dict[str, Any]:
    recs = _run_eu_portal_query(
        "erc", ("ERC AdG 2026", "ERC PoC 2026"), "ERC", "European Research Council",
        "https://erc.europa.eu/", require_erc_division=True, max_records=max_records,
    )
    return {"records": recs, "paginas": 2, "state": "sucesso" if recs else "vazio_confirmado"}


def collect_quantum(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 100) -> dict[str, Any]:
    recs = _run_eu_portal_query(
        "quantum", QUANTUM_TERMS, "EU Quantum Technologies", "European Commission",
        "https://ec.europa.eu/info/funding-tenders/opportunities/portal/", max_records=max_records,
        area_override="Quantum Technologies",
    )
    return {"records": recs, "paginas": len(QUANTUM_TERMS), "state": "sucesso" if recs else "vazio_confirmado"}


def collect_esa_solutions(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20) -> dict[str, Any]:
    base_url = source_row.get("url_oportunidades") or "https://business.esa.int/funding"
    res = safe_request_page(base_url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": res.get("error")}

    links = [
        lk for lk in extract_candidate_links(res["html"], res.get("final_url") or base_url)
        if "business.esa.int/funding/" in lk["href"].lower()
        and not re.search(r"/funding/?$|/intended-tender|/closed-calls|/past-calls", lk["href"], re.IGNORECASE)
    ][:max_records]

    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for lk in links:
        det = safe_request_page(lk["href"], use_browser_fallback=False)
        if not det.get("ok"):
            continue
        fin_u = det.get("final_url") or lk["href"]
        if fin_u in seen_urls:
            continue
        seen_urls.add(fin_u)
        ttl = extract_meta_title(det["html"]) or lk["text"]
        struct_txt = extract_structured_page_text(det["html"])
        pdfs = extract_pdf_links(det["html"], fin_u)
        dl = extract_submission_deadline_strict(struct_txt)
        val_eur = parse_money_text(struct_txt, pais_origem="Europa")
        is_fc = bool(re.search(r"open call for proposals|always open invitation|open continuously|continuous submission", f"{ttl} {struct_txt[:1500]}", re.IGNORECASE))
        # Inspeciona PDFs anexos sempre que prazo (não contínuo) OU valor ainda não foram encontrados
        if (dl is None and not is_fc) or val_eur is None:
            for pdf_u in pdfs[:3]:
                if re.search(r"letter of support", pdf_u, re.IGNORECASE):
                    continue
                ptxt = extract_text_from_pdf_url(pdf_u, max_pages=15)
                if not ptxt:
                    continue
                struct_txt = f"{struct_txt}\n\n[Documento PDF]: {ptxt[:20000]}"
                if dl is None:
                    dl = extract_submission_deadline_strict(ptxt)
                if val_eur is None:
                    val_eur = parse_money_text(ptxt, pais_origem="Europa")
                if (dl is not None or is_fc) and val_eur is not None:
                    break
        records.append(make_base_record(
            id_registro=make_id("esa_solutions", fin_u, ttl),
            entidade="ESA Solutions",
            pais_origem="Europa",
            titulo=ttl,
            descricao_resumida=extract_page_summary(det["html"], max_chars=700) or ttl,
            descricao_completa=struct_txt[:4000],
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="European Space Agency (ESA)",
            valor_financiado=val_eur,
            moeda="EUR",
            data_limite=dl.isoformat() if dl else None,
            fluxo_continuo=1 if (is_fc and dl is None) else 0,
            status_oportunidade="aberto" if (is_fc or (dl and dl >= status_today())) else "desconhecido",
            link_origem=base_url,
            link_detalhe=fin_u,
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="en",
            localidade="Europa",
            texto_bruto=struct_txt[:30000],
            fonte_oficial="esa_solutions",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}
