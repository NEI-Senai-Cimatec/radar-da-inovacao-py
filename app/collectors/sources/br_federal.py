"""Coletores federais e estatais BR: Petrobras SIGITEC, AEB, FAB/DCTA, Embrapa e Embrapii."""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    build_scrape_headers,
    extract_best_summary,
    extract_candidate_links,
    extract_detail_bundle,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict, resolve_schedule
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_ws
from app.domain.validation import extract_call_id


def collect_sigitec(source_row: dict[str, Any], max_pages: int = 10, max_records: int = 200) -> dict[str, Any]:
    portal_url = "https://conexoes-inovacao.petrobras.com.br/conexoesinovacao/s/cooperacoes-tecnologicas?language=pt_BR"
    res = safe_request_page(portal_url, timeout=25.0, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": res.get("error")}

    m_fw = re.search(r"auraFW/javascript/([^/]+)/aura_prod\.js", res["html"]) or re.search(r"fwuid%22%3A%22([^%&\"']+)", res["html"])
    if not m_fw:
        return {"records": [], "paginas": 1, "state": "erro_parser", "mensagem": "fwuid Aura não localizado"}
    fwuid = m_fw.group(1)

    aura_ctx = json.dumps({"mode": "PROD", "fwuid": fwuid, "app": "siteforce:communityApp", "loaded": {}, "dn": [], "globals": {}, "uad": True})
    open_items: list[dict[str, Any]] = []
    pg_count = 0

    for pg in range(max(max_pages, 10)):
        offset = pg * 50
        msg = json.dumps({
            "actions": [{
                "id": "377;a",
                "descriptor": "serviceComponent://ui.force.components.controllers.lists.listViewDataManager.ListViewDataManagerController/ACTION$getItems",
                "callingDescriptor": "UNKNOWN",
                "params": {
                    "filterName": "00BU4000009TpOhMAK",
                    "entityName": "Desafio__c",
                    "pageSize": 50,
                    "layoutType": "LIST",
                    "sortBy": None,
                    "getCount": False,
                    "enableRowActions": False,
                    "offset": offset,
                },
                "storable": True,
            }]
        })
        aura_url = f"https://conexoes-inovacao.petrobras.com.br/conexoesinovacao/s/sfsites/aura?r={int(time.time() * 1000) % 1000000}&ui-force-components-controllers-lists-listViewDataManager.ListViewDataManager.getItems=1"
        try:
            with httpx.Client(timeout=25.0) as client:
                r = client.post(
                    aura_url,
                    headers=build_scrape_headers(referer=portal_url),
                    data={"message": msg, "aura.context": aura_ctx, "aura.pageURI": "/conexoesinovacao/s/cooperacoes-tecnologicas?language=pt_BR", "aura.token": "null"},
                )
            if r.status_code != 200:
                break
            js = r.json()
            lists = ((js.get("actions") or [{}])[0].get("returnValue") or {}).get("result") or []
            if not lists:
                break
            pg_count += 1
            for row in lists:
                st_val = str((row.get("fields") or {}).get("pkl_Status__c") or "").strip().lower()
                if st_val == "aberto":
                    open_items.append(row)
            if len(lists) < 50 or len(open_items) >= max_records:
                break
        except Exception:
            break

    records: list[dict[str, Any]] = []
    for item in open_items[:max_records]:
        rid = item.get("recordId")
        fields = item.get("fields") or {}
        name_txt = str(fields.get("Name") or rid or "")
        detail_fields: dict[str, Any] = {}
        try:
            msg_det = json.dumps({
                "actions": [{
                    "id": "101;a",
                    "descriptor": "aura://RecordUiController/ACTION$getRecordWithFields",
                    "params": {
                        "recordId": rid,
                        "fields": [
                            "Desafio__c.Name", "Desafio__c.pkl_Status__c", "Desafio__c.url_LinkDoDesafio__c",
                            "Desafio__c.pkl_Fase__c", "Desafio__c.mpk_TipoDeChamada__c",
                            "Desafio__c.dat_DataLimiteRecebimentoPreProposta__c", "Desafio__c.pkl_IdiomaDesafio__c",
                            "Desafio__c.pkl_Modulo__c", "Desafio__c.SolucaoEsperadaDetalhada__c",
                        ],
                    },
                }]
            })
            det_u_aura = f"https://conexoes-inovacao.petrobras.com.br/conexoesinovacao/s/sfsites/aura?r={int(time.time() * 1000) % 1000000}&aura.RecordUi.getRecordWithFields=1"
            with httpx.Client(timeout=20.0) as client:
                rd = client.post(det_u_aura, data={"message": msg_det, "aura.context": aura_ctx, "aura.pageURI": "/conexoesinovacao/s/cooperacoes-tecnologicas", "aura.token": "null"})
            if rd.status_code == 200:
                detail_fields = (((rd.json().get("actions") or [{}])[0].get("returnValue") or {}).get("fields") or {})
        except Exception:
            pass

        def _fval(key: str) -> str:
            v = detail_fields.get(key)
            if isinstance(v, dict):
                return str(v.get("value") or v.get("displayValue") or "")
            return str(v or "")

        link_des = _fval("url_LinkDoDesafio__c") or portal_url
        pub_opp: dict[str, Any] = {}
        m_cid = re.search(r"/(?:opportunity|opportunitysigitec)/([0-9]+)", link_des)
        if m_cid:
            try:
                with httpx.Client(timeout=15.0) as client:
                    ro = client.get(f"https://sigitec-competitividade.petrobras.com.br/v2/ms-authorization/opportunity/public-opportunity/{m_cid.group(1)}")
                if ro.status_code == 200:
                    pub_opp = ro.json() or {}
            except Exception:
                pass

        num_op = str(pub_opp.get("numberOP") or "").strip()
        tit = f"OP{num_op} - {pub_opp['titleOP']}" if num_op and pub_opp.get("titleOP") else (pub_opp.get("titleOP") or _fval("Name") or name_txt)
        dl = parse_date_safe(_fval("dat_DataLimiteRecebimentoPreProposta__c")[:10]) or parse_date_safe(str(pub_opp.get("deadlineSubmissionOfProposal") or "")[:10])
        pub = parse_date_safe(str(pub_opp.get("publicationDate") or "")[:10])
        desc = normalize_ws(" ".join(str(x or "") for x in (pub_opp.get("challenge"), pub_opp.get("objective"), pub_opp.get("expectedSolutionDetail") or _fval("SolucaoEsperadaDetalhada__c"))))
        records.append(make_base_record(
            id_registro=make_id("sigitec", num_op or rid or tit, link_des),
            entidade="Petrobras",
            pais_origem="Brasil",
            titulo=tit,
            id_chamada=f"OP{num_op}" if num_op else None,
            descricao_resumida=desc[:700] or tit,
            descricao_completa=desc[:4000] or tit,
            tipo_oportunidade="Fomento à pesquisa",
            modalidade="competitividade",
            area_tematica=f"{pub_opp.get('theme') or ''} - {pub_opp.get('subTheme') or ''}".strip(" -") or _fval("pkl_Modulo__c") or None,
            instituicao_financiadora="Petrobras (SIGITEC / Conexões para Inovação)",
            data_publicacao=pub.isoformat() if pub else None,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto",
            status_oficial="aberto",
            link_origem=portal_url,
            link_detalhe=link_des,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="sigitec",
        ))
    return {"records": records, "paginas": pg_count, "state": "sucesso" if records else "vazio_confirmado"}


def collect_aeb(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.gov.br/aeb/pt-br/acesso-a-informacao/concurso-e-processos-seletivos"
    res = safe_request_page(url, use_browser_fallback=False)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    soup = BeautifulSoup(res["html"], "lxml")
    core = soup.select_one("#content-core") or soup
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    estado = "aberto"
    for el in core.select("h2, h3, h4, p, li"):
        txt_l = el.get_text(" ", strip=True).lower()
        if "encerrad" in txt_l:
            estado = "encerrado"
        elif "abert" in txt_l:
            estado = "aberto"
        for a in el.select("a[href]"):
            tit = normalize_ws(a.get_text(" ", strip=True))
            href = resolve_url(url, a.get("href"))
            if not href or href in seen:
                continue
            if re.search(r"concursos?\s+p[uú]blicos?|planalto\.gov\.br|/(?:decreto|legislacao)|^(?:decreto|lei|portaria)\s+n[º°o]", f"{tit} {href}", re.IGNORECASE):
                continue
            seen.add(href)
            txt_d = extract_text_from_pdf_url(href, max_pages=10) if href.lower().endswith(".pdf") else ""
            if not txt_d:
                det = safe_request_page(href, use_browser_fallback=False)
                txt_d = extract_structured_page_text(det["html"]) if det.get("ok") else tit
            if len(re.sub(r"[^A-Za-z0-9À-ÿ]", "", tit)) <= 3:
                m_tit = re.search(r"((?:EDITAL|CHAMADA(?:\s+P[UÚ]BLICA)?|AVISO)\s+N[º°o]?\s*[\d./-]+[^\n]{0,140})", txt_d or "", re.IGNORECASE)
                if m_tit:
                    tit = normalize_ws(m_tit.group(1))
                else:
                    tit = extract_best_summary(txt_d or "", max_chars=140)
            if not tit or len(re.sub(r"[^A-Za-z0-9À-ÿ]", "", tit)) <= 3:
                continue
            dl = extract_submission_deadline_strict(txt_d)
            val_fin = parse_money_text(txt_d, pais_origem="Brasil")
            summary = extract_best_summary(txt_d, title=tit, max_chars=700) or txt_d[:700] or tit
            obs = None
            if val_fin is None and re.search(r"n[aã]o\s+(?:constitui|prev[eê]|envolve)\s+transfer[eê]ncia\s+de\s+recursos", txt_d or "", re.IGNORECASE):
                obs = "Chamamento público sem transferência direta de recursos financeiros (segundo o edital)."
            records.append(make_base_record(
                id_registro=make_id("aeb", href, tit),
                entidade="AEB",
                pais_origem="Brasil",
                titulo=tit[:280],
                descricao_resumida=summary[:700],
                descricao_completa=(txt_d or tit)[:4000],
                texto_bruto=(txt_d or "")[:30000] or None,
                instituicao_financiadora="Agência Espacial Brasileira - AEB",
                valor_financiado=val_fin,
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade=estado,
                status_oficial=estado,
                link_origem=url,
                link_detalhe=href,
                link_documento_pdf=href if href.lower().endswith(".pdf") else None,
                observacoes=obs,
                idioma="pt",
                localidade="Brasil",
                fonte_oficial="aeb",
            ))
            if len(records) >= max_records:
                break
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_fab_dcta(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://ieav.dcta.mil.br/index.php/editais"
    res = safe_request_page(url, timeout=25.0, use_browser_fallback=True)
    if not res.get("ok"):
        time.sleep(2.0)
        res = safe_request_page(url, timeout=30.0, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    soup = BeautifulSoup(res["html"], "lxml")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in soup.select(".com-content-article__body p, main p"):
        a = p.select_one("a[href]")
        if not a:
            continue
        tit = normalize_ws(a.get_text(" ", strip=True))
        href = resolve_url(url, a.get("href"))
        if not tit or not href or href in seen or not re.search(r"chamada", tit, re.IGNORECASE):
            continue
        seen.add(href)
        det = safe_request_page(href, use_browser_fallback=True)
        docs = []
        pdfs = []
        text_parts: list[str] = []
        if det.get("ok"):
            page_txt = extract_structured_page_text(det["html"])
            if page_txt:
                text_parts.append(page_txt[:15000])
            pdfs = extract_pdf_links(det["html"], href)
            for idx, pu in enumerate(pdfs[:5], start=1):
                ptxt = extract_text_from_pdf_url(pu, max_pages=12)
                if ptxt:
                    text_parts.append(ptxt[:15000])
                    docs.append({
                        "events": extract_labeled_events(ptxt),
                        "retificado": bool(re.search(r"retific", pu, re.IGNORECASE)),
                        "nome": pu.split("/")[-1],
                        "ordem": idx + (10 if re.search(r"retific", pu, re.IGNORECASE) else 0),
                    })
        full_txt = "\n\n".join(text_parts) or tit
        sched = resolve_schedule(docs)
        val_fin = parse_money_text(full_txt, pais_origem="Brasil")
        summary = extract_best_summary(full_txt, title=tit, max_chars=700) or tit
        obs = None
        if val_fin is None and re.search(r"\bsem\s+(?:transfer[eê]ncia|repasse|pagamento|remunera[cç][aã]o)\b|\bbolsa[s]?\b|\bcapes\b", full_txt, re.IGNORECASE):
            obs = "Valor global não especificado no edital/anexos consultados."
        records.append(make_base_record(
            id_registro=make_id("fab_dcta", extract_call_id(tit) or href, tit),
            entidade="DCTA/FAB",
            pais_origem="Brasil",
            titulo=tit,
            id_chamada=extract_call_id(tit),
            descricao_resumida=summary[:700],
            descricao_completa=full_txt[:4000],
            texto_bruto=full_txt[:30000],
            tipo_oportunidade="Bolsas" if "capa" in tit.lower() else "Fomento à pesquisa",
            instituicao_financiadora="Departamento de Ciência e Tecnologia Aeroespacial - FAB",
            valor_financiado=val_fin,
            data_publicacao=sched["data_publicacao"].isoformat() if sched.get("data_publicacao") else None,
            data_abertura=sched["data_abertura"].isoformat() if sched.get("data_abertura") else None,
            data_limite=str(sched.get("data_limite") or "")[:10] or None,
            status_oportunidade="aberto" if sched.get("data_limite") else "desconhecido",
            link_origem=url,
            link_detalhe=href,
            link_documento_pdf=pdfs[0] if pdfs else None,
            observacoes=obs,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="fab_dcta",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_embrapa(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.embrapa.br/acessoainformacao/editais"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    soup = BeautifulSoup(res["html"], "lxml")
    records: list[dict[str, Any]] = []
    for li in soup.select("li.embp-latest-news_item"):
        a = li.select_one("a[href]")
        if not a:
            continue
        tit = normalize_ws(a.get_text(" ", strip=True))
        href = resolve_url(url, a.get("href"))
        if not tit or not href:
            continue
        if re.search(r"\b(?:preg[aã]o\s+eletr[oô]nico|dispensa\s+de\s+licita[cç][aã]o|srp|inexigibilidade|pe\s+\d+[-/]\d{4})\b", tit, re.IGNORECASE):
            continue
        bun = extract_detail_bundle(href, fallback_title=tit, use_browser_fallback=False, pais_origem="Brasil", follow_subpages=False)
        full_txt = (bun.get("text") if bun.get("ok") else "") or tit
        desc = (bun.get("summary") if bun.get("ok") else "") or extract_best_summary(full_txt, title=tit, max_chars=700) or tit
        dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
        val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
        pdfs = bun.get("pdfs") or []
        records.append(make_base_record(
            id_registro=make_id("embrapa", href, tit),
            entidade="Embrapa",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=desc[:700],
            descricao_completa=full_txt[:4000],
            texto_bruto=full_txt[:25000] if bun.get("ok") else None,
            instituicao_financiadora="EMBRAPA",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
            link_origem=url,
            link_detalhe=href,
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="embrapa",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_embrapii(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 25) -> dict[str, Any]:
    url = "https://embrapii.org.br/transparencia/"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    soup = BeautifulSoup(res["html"], "lxml")
    container = soup.select_one("#chamadas") or soup.select_one(".listagem-chamadas-publicas") or soup
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in container.select(".single-item-listagem, .single-chamada-publica"):
        t_el = item.select_one(".title-single-item-listagem, .title-single-chamada-publica, h3, h4")
        a_el = item.select_one("a[href*='chamadas-publicas'], a[href]")
        if not a_el:
            continue
        det_u = resolve_url(url, a_el.get("href"))
        tit = normalize_ws(t_el.get_text(" ", strip=True)) if t_el else normalize_ws(a_el.get_text(" ", strip=True))
        if not det_u or det_u in seen:
            continue
        seen.add(det_u)

        bun = extract_detail_bundle(det_u, fallback_title=tit, use_browser_fallback=False, pais_origem="Brasil", follow_subpages=True)
        desc = tit
        full_txt = tit
        dl = None
        val_fin = None
        pdfs: list[str] = []
        st_of = "aberto"
        if bun.get("ok"):
            full_txt = bun.get("text") or tit
            desc = bun.get("summary") or extract_best_summary(full_txt, html_text=bun.get("html") or "", title=tit, max_chars=700) or tit
            dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
            val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
            pdfs = bun.get("pdfs") or []
            if re.search(r"adiamento do cronograma|chamada suspensa", full_txt, re.IGNORECASE):
                st_of = "suspenso"

        records.append(make_base_record(
            id_registro=make_id("embrapii", tit, det_u),
            entidade="EMBRAPII",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=desc[:700],
            descricao_completa=full_txt[:4000],
            texto_bruto=full_txt[:40000],
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="EMBRAPII",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade=st_of if st_of != "aberto" else ("aberto" if (dl and dl >= status_today()) else "desconhecido"),
            status_oficial=st_of,
            link_origem=url,
            link_detalhe=det_u,
            link_documento_pdf=pdfs[0] if pdfs else None,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="embrapii",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}
