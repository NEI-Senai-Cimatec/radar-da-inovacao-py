"""Coletores regionais, estaduais e fundações BR: BNB FUNDECI, Hubine BNB, FUNCAP, CODEVASF, SUDENE, PNCP, SEBRAE, FAPESP, FAPERJ."""
from __future__ import annotations

import re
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
    extract_text_from_doc_url,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    resolve_url,
    safe_request_page,
)
from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict, resolve_schedule
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_text, normalize_ws
from app.domain.validation import extract_call_id


def collect_bnb_fundeci(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 15) -> dict[str, Any]:
    url = "https://www.bnb.gov.br/fundeci/editais"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    soup = BeautifulSoup(res["html"], "lxml")
    records: list[dict[str, Any]] = []
    for li in soup.select("li.list-group-item"):
        a = li.select_one("a[href]")
        if not a:
            continue
        tit = normalize_ws(a.get_text(" ", strip=True))
        href = resolve_url(url, a.get("href"))
        if not re.search(r"edital|chamada", tit, re.IGNORECASE):
            continue
        lbl = normalize_ws(li.select_one("span.label-item").get_text(" ", strip=True)) if li.select_one("span.label-item") else ""
        st_of = "encerrado" if re.search(r"encerrad|conclu[ií]d", lbl, re.IGNORECASE) else "aberto"
        dl = None
        val = None
        pdf_u = None
        full_txt = tit
        best_sum = tit
        bun = extract_detail_bundle(href, fallback_title=tit, use_browser_fallback=True, pais_origem="Brasil", follow_subpages=True)
        if bun.get("ok"):
            full_txt = bun.get("text") or tit
            best_sum = bun.get("summary") or extract_best_summary(full_txt, html_text=bun.get("html") or "", title=tit, max_chars=700) or tit
            dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
            val = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
            pdfs = bun.get("pdfs") or []
            pdf_u = pdfs[0] if pdfs else None
        records.append(make_base_record(
            id_registro=make_id("bnb_fundeci", href, tit),
            entidade="BNB",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=best_sum[:700],
            descricao_completa=full_txt[:4000],
            texto_bruto=full_txt[:40000],
            instituicao_financiadora="Banco do Nordeste - FUNDECI",
            valor_financiado=val,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade=st_of,
            status_oficial=st_of,
            link_origem=url,
            link_detalhe=href,
            link_documento_pdf=pdf_u,
            idioma="pt",
            localidade="Nordeste",
            fonte_oficial="bnb_fundeci",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_bnb_hubine(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 10) -> dict[str, Any]:
    url = "https://www.bnb.gov.br/hub-de-inovacao"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    records: list[dict[str, Any]] = []
    seen_hub: set[str] = set()
    for lk in extract_candidate_links(res["html"], url):
        if (re.search(r"\.pdf(?:[/?#]|$)", lk["href"], re.IGNORECASE) or re.search(r"edital|chamada|regulamento|sele[cç][aã]o|inscri", lk["text"], re.IGNORECASE)) and "coworking" not in lk["href"].lower():
            if lk["href"] in seen_hub:
                continue
            seen_hub.add(lk["href"])
            tit = lk["text"] or "Chamada Hubine BNB"
            is_pdf = bool(re.search(r"\.pdf(?:[/?#]|$)", lk["href"], re.IGNORECASE))
            full_txt = tit
            dl = None
            val = None
            pdf_u = lk["href"] if is_pdf else None
            if is_pdf:
                ptxt = extract_text_from_doc_url(lk["href"], max_pages=20)
                if ptxt:
                    full_txt = ptxt
                    dl = extract_submission_deadline_strict(ptxt)
                    val = parse_money_text(ptxt, pais_origem="Brasil")
            else:
                bun = extract_detail_bundle(lk["href"], fallback_title=tit, use_browser_fallback=True, pais_origem="Brasil")
                if bun.get("ok"):
                    full_txt = bun.get("text") or tit
                    dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
                    val = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
                    if bun.get("pdfs"):
                        pdf_u = bun["pdfs"][0]
            best_sum = extract_best_summary(full_txt, title=tit, max_chars=700) or tit
            records.append(make_base_record(
                id_registro=make_id("bnb_hubine", lk["href"], tit),
                entidade="BNB",
                pais_origem="Brasil",
                titulo=tit,
                descricao_resumida=best_sum[:700],
                descricao_completa=full_txt[:4000] if full_txt else None,
                texto_bruto=full_txt[:30000] if full_txt else None,
                instituicao_financiadora="Banco do Nordeste - Hubine",
                valor_financiado=val,
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
                link_origem=url,
                link_detalhe=lk["href"],
                link_documento_pdf=pdf_u,
                idioma="pt",
                localidade="Nordeste",
                fonte_oficial="bnb_hubine",
            ))
            if len(records) >= max_records:
                break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}





def collect_funcap(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    url = "https://montenegro.funcap.ce.gov.br/sugba/editais-site-wordpress/"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    soup = BeautifulSoup(res["html"], "lxml")
    blocks = sorted(
        soup.select("div.bloco-ano-edital"),
        key=lambda b: str(b.get("id") or ""),
        reverse=True,
    )
    records: list[dict[str, Any]] = []
    for blk in blocks or [soup]:
        for tr_tit in blk.select("tr.linha-titulo-edital"):
            tit = normalize_ws(tr_tit.get_text(" ", strip=True))
            tit = re.sub(r"^\s*[-–]\s*|\s*Acesso\s+[àa]s\s+consultas.*$", "", tit, flags=re.IGNORECASE).strip()
            if not tit:
                continue
            docs = []
            pdf_texts: list[str] = []
            main_pdf = None
            sib = tr_tit.find_next_sibling("tr")
            ord_idx = 0
            while sib and "linha-titulo-edital" not in (sib.get("class") or []):
                for a in sib.select("a[href]"):
                    pu = resolve_url(url, a.get("href"))
                    atxt = normalize_ws(a.get_text(" ", strip=True))
                    if pu and pu.lower().endswith(".pdf") and not re.search(r"resultado|lista|homolog|recurso|classifica", atxt, re.IGNORECASE):
                        if main_pdf is None and re.search(r"edital|chamada", f"{atxt} {pu}", re.IGNORECASE):
                            main_pdf = pu
                        if len(docs) < 3:
                            ord_idx += 1
                            ptxt = extract_text_from_pdf_url(pu, max_pages=15)
                            if ptxt:
                                pdf_texts.append(ptxt[:18000])
                                docs.append({
                                    "events": extract_labeled_events(ptxt),
                                    "retificado": bool(re.search(r"adendo|errata|retifica|prorroga", atxt, re.IGNORECASE)),
                                    "nome": atxt,
                                    "ordem": ord_idx + (10 if re.search(r"adendo|errata|retifica|prorroga", atxt, re.IGNORECASE) else 0),
                                })
                sib = sib.find_next_sibling("tr")

            sched = resolve_schedule(docs)
            full_txt = "\n\n".join(pdf_texts) or tit
            dl_s = str(sched.get("data_limite") or "")[:10] or None
            if dl_s is None and pdf_texts:
                dl_fb = extract_submission_deadline_strict(full_txt)
                dl_s = dl_fb.isoformat() if dl_fb else None
            val_fin = parse_money_text(full_txt, pais_origem="Brasil")
            best_sum = extract_best_summary(full_txt, title=tit, max_chars=700) or tit
            today_iso = status_today().isoformat()
            st_op = "encerrado" if (dl_s and dl_s < today_iso) else ("aberto" if dl_s else "desconhecido")
            records.append(make_base_record(
                id_registro=make_id("funcap", extract_call_id(tit) or main_pdf or tit, tit),
                entidade="FUNCAP",
                pais_origem="Brasil",
                titulo=tit,
                id_chamada=extract_call_id(tit),
                descricao_resumida=best_sum[:700],
                descricao_completa=full_txt[:4000],
                texto_bruto=full_txt[:30000] if pdf_texts else None,
                instituicao_financiadora="FUNCAP",
                valor_financiado=val_fin,
                data_publicacao=sched["data_publicacao"].isoformat() if sched.get("data_publicacao") else None,
                data_abertura=sched["data_abertura"].isoformat() if sched.get("data_abertura") else None,
                data_limite=dl_s,
                status_oportunidade=st_op,
                link_origem=url,
                link_detalhe=main_pdf or url,
                link_documento_pdf=main_pdf,
                idioma="pt",
                localidade="Ceará",
                fonte_oficial="funcap",
            ))
            if len(records) >= max_records:
                break
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_codevasf(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 10) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://www.codevasf.gov.br/acesso-a-informacao/licitacoes-e-editais"
    res = safe_request_page(url, use_browser_fallback=True)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    if res.get("ok"):
        for lk in extract_candidate_links(res["html"], url):
            if re.search(r"edital|chamada|irrigacao|recursos hidricos|inovacao|agro", lk["text"], re.IGNORECASE) and len(lk["text"]) >= 12:
                href = lk["href"]
                if href in seen:
                    continue
                seen.add(href)
                bun = extract_detail_bundle(href, fallback_title=lk["text"], use_browser_fallback=True, pais_origem="Brasil", follow_subpages=False)
                full_txt = (bun.get("text") if bun.get("ok") else "") or lk["text"]
                desc = (bun.get("summary") if bun.get("ok") else "") or extract_best_summary(full_txt, title=lk["text"], max_chars=700) or lk["text"]
                dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
                val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
                records.append(make_base_record(
                    id_registro=make_id("codevasf", href, lk["text"]),
                    entidade="Codevasf",
                    pais_origem="Brasil",
                    titulo=lk["text"],
                    descricao_resumida=desc[:700],
                    descricao_completa=full_txt[:4000],
                    instituicao_financiadora="CODEVASF",
                    campus="Sertão",
                    valor_financiado=val_fin,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
                    link_origem=url,
                    link_detalhe=href,
                    link_documento_pdf=(bun.get("pdfs") or [None])[0],
                    idioma="pt",
                    localidade="Nordeste",
                    fonte_oficial="codevasf",
                ))
                if len(records) >= max_records:
                    break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_sudene(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 10) -> dict[str, Any]:
    url = "https://www.gov.br/sudene/pt-br/assuntos/prdne"
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # 1) Consulta à API PNCP Search (editais com menção à SUDENE/PRDNE)
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get(
                f"https://pncp.gov.br/api/search/?q=SUDENE&tipos_documento=edital&ordenacao=-data&pagina=1&tam_pagina={min(max_records, 20)}",
                headers=build_scrape_headers(accept="application/json"),
            )
        if r.status_code == 200 and r.content:
            for it in (r.json().get("items") or []):
                obj = normalize_ws(it.get("description") or it.get("title") or "")
                org = normalize_ws(it.get("orgao_nome") or "")
                if not obj or not re.search(r"sudene|prdne|fdne|semi[aá]rido|inova[cç][aã]o|pesquisa", f"{obj} {org}", re.IGNORECASE):
                    continue
                det_u = resolve_url("https://pncp.gov.br", it.get("item_url") or "") or "https://pncp.gov.br"
                dl = parse_date_safe(str(it.get("data_fim_vigencia") or it.get("data_publicacao_pncp") or "").split("T")[0])
                val_fin = it.get("valor_global")
                rid = make_id("sudene", it.get("numero_controle_pncp") or obj, det_u)
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
                records.append(make_base_record(
                    id_registro=rid,
                    entidade="SUDENE",
                    pais_origem="Brasil",
                    titulo=(it.get("title") or obj)[:280],
                    descricao_resumida=obj[:700],
                    tipo_oportunidade="Fomento à pesquisa" if re.search(r"fomento|prdne|pesquisa|inova", obj, re.IGNORECASE) else "Licitação",
                    instituicao_financiadora=org or "SUDENE",
                    campus="Sertão",
                    valor_financiado=float(val_fin) if isinstance(val_fin, (int, float)) and val_fin > 0 else None,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
                    link_origem=url,
                    link_detalhe=det_u,
                    idioma="pt",
                    localidade="Nordeste",
                    fonte_oficial="sudene",
                ))
                if len(records) >= max_records:
                    break
    except Exception:
        pass

    # 2) Páginas institucionais SUDENE (gov.br/sudene) enriquecidas via detail bundle
    if len(records) < max_records:
        for ep in (
            "https://www.gov.br/sudene/pt-br/assuntos/prdne",
            "https://www.gov.br/sudene/pt-br/assuntos",
            "https://www.gov.br/sudene/pt-br/acesso-a-informacao/licitacoes-e-contratos",
        ):
            res = safe_request_page(ep, use_browser_fallback=True)
            if not res.get("ok"):
                continue
            for lk in extract_candidate_links(res["html"], res["final_url"]):
                if not re.search(r"edital|chamada|prdne|fdne|fomento|inova", f"{lk['text']} {lk['href']}", re.IGNORECASE) or len(lk["text"]) < 10:
                    continue
                if re.search(r"/assuntos/?$|/prdne/?$|#content", lk["href"], re.IGNORECASE) and lk["href"].rstrip("/") == ep.rstrip("/"):
                    continue
                rid = make_id("sudene", lk["href"], lk["text"])
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
                bun = extract_detail_bundle(lk["href"], fallback_title=lk["text"], use_browser_fallback=False, pais_origem="Brasil", follow_subpages=False)
                full_txt = (bun.get("text") if bun.get("ok") else "") or lk["text"]
                desc = (bun.get("summary") if bun.get("ok") else "") or extract_best_summary(full_txt, title=lk["text"], max_chars=700) or lk["text"]
                dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
                val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
                records.append(make_base_record(
                    id_registro=rid,
                    entidade="SUDENE",
                    pais_origem="Brasil",
                    titulo=lk["text"],
                    descricao_resumida=desc[:700],
                    descricao_completa=full_txt[:4000],
                    instituicao_financiadora="SUDENE",
                    campus="Sertão",
                    valor_financiado=val_fin,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
                    link_origem=res["final_url"],
                    link_detalhe=lk["href"],
                    link_documento_pdf=(bun.get("pdfs") or [None])[0],
                    idioma="pt",
                    localidade="Nordeste",
                    fonte_oficial="sudene",
                ))
                if len(records) >= max_records:
                    break
            if len(records) >= max_records:
                break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_pncp_gov(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 25) -> dict[str, Any]:
    api_url = (
        "https://pncp.gov.br/api/search/"
        f"?q=inova%C3%A7%C3%A3o+pesquisa+desenvolvimento+tecnologia&tipos_documento=edital&ordenacao=-data&pagina=1&tam_pagina={min(max_records, 25)}"
    )
    items: list[dict[str, Any]] = []
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get(api_url, headers=build_scrape_headers(accept="application/json, */*"))
        if r.status_code == 200 and r.content:
            items = r.json().get("items") or []
    except Exception:
        items = []

    if not items:
        return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": "PNCP Search API indisponível ou bloqueada"}

    records: list[dict[str, Any]] = []
    for it in items[:max_records]:
        obj = normalize_ws(it.get("description") or it.get("title") or "")
        if not obj:
            continue
        org = normalize_ws(it.get("orgao_nome") or "PNCP Gov")
        det_u = resolve_url("https://pncp.gov.br", it.get("item_url") or "") or "https://pncp.gov.br"
        dl = parse_date_safe(str(it.get("data_fim_vigencia") or "").split("T")[0])
        val_fin = it.get("valor_global")
        records.append(make_base_record(
            id_registro=make_id("pncp_gov", it.get("numero_controle_pncp") or obj, det_u),
            entidade=org,
            pais_origem="Brasil",
            titulo=(it.get("title") or obj)[:280],
            subtitulo=f"PNCP: {it.get('numero_controle_pncp') or ''}".strip(": "),
            descricao_resumida=obj[:700],
            tipo_oportunidade="Licitação",
            modalidade=it.get("modalidade_licitacao_nome"),
            instituicao_financiadora=org,
            valor_financiado=float(val_fin) if isinstance(val_fin, (int, float)) and val_fin > 0 else None,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (dl and dl >= status_today()) else "desconhecido",
            link_origem="https://pncp.gov.br/",
            link_detalhe=det_u,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="pncp_gov",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_sebrae(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 10) -> dict[str, Any]:
    url = "https://sebrae.com.br/sites/PortalSebrae/canais_adicionais/conheca_editais"
    res = safe_request_page(url, use_browser_fallback=True)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    if res.get("ok"):
        for lk in extract_candidate_links(res["html"], url):
            if re.search(r"edital|chamada|catalisa|sebraetec|inova|ali\b", lk["text"], re.IGNORECASE) and len(lk["text"]) >= 12:
                href = lk["href"]
                if href in seen:
                    continue
                seen.add(href)
                bun = extract_detail_bundle(href, fallback_title=lk["text"], use_browser_fallback=True, pais_origem="Brasil", follow_subpages=False)
                full_txt = (bun.get("text") if bun.get("ok") else "") or lk["text"]
                desc = (bun.get("summary") if bun.get("ok") else "") or extract_best_summary(full_txt, title=lk["text"], max_chars=700) or lk["text"]
                dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
                val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
                pdfs = bun.get("pdfs") or []
                is_fc = bool(re.search(r"fluxo cont[ií]nuo|inscri[cç][oõ]es abertas|qualquer momento", full_txt, re.IGNORECASE)) or dl is None
                obs = None
                if val_fin is None and is_fc:
                    obs = "Programa de fluxo contínuo/subsídio variável por porte e demanda (Sebraetec/ALI)."
                records.append(make_base_record(
                    id_registro=make_id("sebrae", href, lk["text"]),
                    entidade="Sebrae e SENAI",
                    pais_origem="Brasil",
                    titulo=lk["text"],
                    descricao_resumida=desc[:700],
                    descricao_completa=full_txt[:4000],
                    texto_bruto=full_txt[:25000] if bun.get("ok") else None,
                    tipo_oportunidade="Subvenção econômica",
                    instituicao_financiadora="SEBRAE",
                    campus="Startups",
                    valor_financiado=val_fin,
                    data_limite=dl.isoformat() if dl else None,
                    status_oportunidade="aberto" if (is_fc or (dl and dl >= status_today())) else "desconhecido",
                    fluxo_continuo=1 if (is_fc and dl is None) else 0,
                    link_origem=url,
                    link_detalhe=href,
                    link_documento_pdf=pdfs[0] if pdfs else None,
                    observacoes=obs,
                    idioma="pt",
                    localidade="Brasil",
                    fonte_oficial="sebrae",
                ))
                if len(records) >= max_records:
                    break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_fapesp(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    url = "https://fapesp.br/chamadas"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    soup_fp = BeautifulSoup(res["html"], "lxml")
    main_links = soup_fp.select("main a[href], article a[href]")
    cands = (
        [{"href": resolve_url(url, a.get("href")), "text": normalize_ws(a.get_text(" ", strip=True))} for a in main_links]
        if main_links
        else extract_candidate_links(res["html"], url)
    )
    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for lk in cands:
        href = lk.get("href") or ""
        tit = lk.get("text") or ""
        norm_tit = normalize_text(tit)
        if not (re.search(r"fapesp\.br/\d{4,6}/?$|pipe|pite|chamada|edital", href, re.IGNORECASE) and len(tit) >= 15):
            continue
        if norm_tit in {
            "chamadas de propostas", "consulta aos dados da instituicao", "para as empresas",
            "chamadas abertas", "todas as chamadas", "mais informacoes", "como submeter",
            "bolsas no pais", "auxilios a pesquisa",
        }:
            continue
        if href in seen_urls or re.search(
            r"/chamadas/?$|estrategias-de-fomento|/2185/chamadas|comosubmeter|execucao|auxilios/?$|/bolsas/?$|/instituicao|/indicadores|/transparencia",
            href,
            re.IGNORECASE,
        ):
            continue
        seen_urls.add(href)
        tit = lk["text"]
        full_txt = tit
        best_sum = tit
        dl = None
        val_fin = None
        pdf_u = None
        det_url = href
        bun = extract_detail_bundle(href, fallback_title=tit, use_browser_fallback=True, pais_origem="Brasil", follow_subpages=True)
        if bun.get("ok"):
            det_url = bun.get("url") or href
            full_txt = bun.get("text") or tit
            best_sum = bun.get("summary") or extract_best_summary(full_txt, html_text=bun.get("html") or "", title=tit, max_chars=700) or tit
            dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
            val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
            if bun.get("pdfs"):
                pdf_u = bun["pdfs"][0]
        if (not dl and not val_fin and not pdf_u) and (normalize_text(best_sum) == norm_tit or len(full_txt) < 160):
            continue
        records.append(make_base_record(
            id_registro=make_id("fapesp", href, tit),
            entidade="FAPESP",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=best_sum[:700],
            descricao_completa=full_txt[:4000] if full_txt else None,
            texto_bruto=full_txt[:40000] if full_txt else None,
            instituicao_financiadora="FAPESP",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="aberto" if (not dl or dl >= status_today()) else "encerrado",
            link_origem=url,
            link_detalhe=det_url,
            link_documento_pdf=pdf_u,
            idioma="pt",
            localidade="São Paulo",
            fonte_oficial="fapesp",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}





def collect_faperj(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    url = "https://www.faperj.br/?id=28.5.7"
    res = safe_request_page(url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for lk in extract_candidate_links(res["html"], url):
        href = lk["href"]
        tit = lk["text"]
        if href in seen_urls or len(tit) < 12:
            continue
        if re.search(r"resultado|listagem|lista\s+das|lista\s+de\s+bolsas|homolog|errata|retifica|veja\s+a\s+lista|confira\s+a\s+listagem|galeria|conselho|sobre|quem-somos", f"{tit} {href}", re.IGNORECASE):
            continue
        is_pdf = href.lower().endswith(".pdf")
        if not (is_pdf or re.search(r"edital|chamada|aux[ií]lio|programa\s+de\s+apoio", tit, re.IGNORECASE)):
            continue
        if not re.search(r"edital|chamada|aux[ií]lio", f"{tit} {href.split('/')[-1]}", re.IGNORECASE):
            continue
        seen_urls.add(href)
        is_pdf = href.lower().endswith(".pdf")
        full_txt = tit
        dl = None
        val_fin = None
        pdf_u = href if is_pdf else None
        if is_pdf:
            ptxt = extract_text_from_pdf_url(href, max_pages=12)
            if ptxt:
                full_txt = ptxt
                dl = extract_submission_deadline_strict(ptxt)
                val_fin = parse_money_text(ptxt, pais_origem="Brasil")
        else:
            bun = extract_detail_bundle(href, fallback_title=tit, use_browser_fallback=False, pais_origem="Brasil", follow_subpages=False)
            if bun.get("ok"):
                full_txt = bun.get("text") or tit
                dl = parse_date_safe(bun["deadline"]) if bun.get("deadline") else extract_submission_deadline_strict(full_txt)
                val_fin = bun.get("valor_financiado") or parse_money_text(full_txt, pais_origem="Brasil")
                if bun.get("pdfs"):
                    pdf_u = bun["pdfs"][0]
        best_sum = extract_best_summary(full_txt, title=tit, max_chars=700) or tit
        records.append(make_base_record(
            id_registro=make_id("faperj", href, tit),
            entidade="FAPERJ",
            pais_origem="Brasil",
            titulo=tit[:280],
            descricao_resumida=best_sum[:700],
            descricao_completa=full_txt[:4000],
            texto_bruto=full_txt[:25000] if len(full_txt) > len(tit) else None,
            instituicao_financiadora="FAPERJ",
            valor_financiado=val_fin,
            data_limite=dl.isoformat() if dl else None,
            status_oportunidade="encerrado" if (dl and dl < status_today()) else ("aberto" if dl else "desconhecido"),
            link_origem=url,
            link_detalhe=href,
            link_documento_pdf=pdf_u,
            idioma="pt",
            localidade="Rio de Janeiro",
            fonte_oficial="faperj",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_ics(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    url = source_row.get("url_oportunidades") or "https://climaesociedade.org/editais/"
    res = safe_request_page(url, timeout=20.0, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}
    soup = BeautifulSoup(res["html"], "lxml")
    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for a in soup.select("a[href*='/edital/']"):
        href = resolve_url(url, a.get("href"))
        tit = normalize_ws(a.get_text(" ", strip=True))
        if not href or not tit or len(tit) < 10 or href in seen_urls:
            continue
        seen_urls.add(href)
        det = safe_request_page(href, timeout=15.0)
        det_txt = extract_structured_page_text(det["html"])[:15000] if det.get("ok") else ""
        sched = resolve_schedule([{"events": extract_labeled_events(det_txt), "ordem": 1}]) if det_txt else {}
        dl_s = str(sched.get("data_limite") or "")[:10] or None
        val_fin = parse_money_text(det_txt, pais_origem="Brasil") if det_txt else None
        is_closed = bool(re.search(r"inscri[çc][õo]es\s+encerradas|edital\s+encerrado|chamada\s+encerrada", det_txt[:1500], re.IGNORECASE))
        st_op = "encerrado" if (is_closed or (dl_s and dl_s < status_today().isoformat())) else ("aberto" if dl_s else "desconhecido")
        records.append(make_base_record(
            id_registro=make_id("ics", href, tit),
            entidade="iCS",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=(extract_best_summary(det_txt, html_text=(det["html"] if det.get("ok") else ""), title=tit, max_chars=700) or det_txt[:450]) if det_txt else tit,
            descricao_completa=det_txt[:4000] if det_txt else None,
            texto_bruto=det_txt[:15000] if det_txt else None,
            tipo_oportunidade="Fomento à pesquisa",
            instituicao_financiadora="Instituto Clima e Sociedade (iCS)",
            valor_financiado=val_fin,
            data_limite=dl_s,
            status_oportunidade=st_op,
            link_origem=url,
            link_detalhe=href,
            idioma="pt",
            localidade="Brasil",
            fonte_oficial="ics",
        ))
        if len(records) >= max_records:
            break
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}


def collect_fapemig(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    """Coletor dedicado FAPEMIG via API REST WP oficial (fapemig-chamadas-e-editais/v1/chamadas)."""
    api_base = "https://api.site.fapemig.br/wp-json/fapemig-chamadas-e-editais/v1/chamadas"
    headers = build_scrape_headers(accept="application/json, */*")
    items: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    with httpx.Client(timeout=20.0) as client:
        for st_param in ("aberta", "fluxo_continuo", ""):
            if len(items) >= max_records:
                break
            params = f"?per_page={min(30, max(10, max_records))}"
            if st_param:
                params += f"&status_chamada={st_param}"
            try:
                r = client.get(f"{api_base}{params}", headers=headers)
                if r.status_code != 200 or not r.content:
                    continue
                for it in (r.json().get("data") or []):
                    cid = int(it.get("id") or 0)
                    if cid and cid in seen_ids:
                        continue
                    if cid:
                        seen_ids.add(cid)
                    items.append(it)
                    if len(items) >= max_records:
                        break
            except Exception:
                continue

    if not items:
        return {"records": [], "paginas": 0, "state": "erro_rede", "mensagem": "API FAPEMIG indisponível"}

    records: list[dict[str, Any]] = []
    today = status_today()
    for it in items[:max_records]:
        tit = normalize_ws(it.get("titulo") or "")
        if not tit:
            continue
        slug = str(it.get("slug") or "").strip()
        det_u = f"https://fapemig.br/oportunidades/chamadas-e-editais/{slug}" if slug else "https://fapemig.br/oportunidades/chamadas-e-editais"
        st_cham = str(it.get("status_chamada") or "").strip().lower()
        fluxo_tp = str(it.get("fluxo_tipo") or "").strip().lower()
        is_fc = st_cham == "fluxo_continuo" or fluxo_tp == "continuo"

        raw_desc = normalize_ws(re.sub(r"<[^>]+>", " ", str(it.get("descricao_chamada") or "")))
        elig_txt = normalize_ws(re.sub(r"<[^>]+>", " ", str(it.get("quem_pode_participar") or "")))
        fin_txt = normalize_ws(re.sub(r"<[^>]+>", " ", str(it.get("o_que_pode_ser_financiado") or "")))
        full_txt = "\n\n".join(x for x in (raw_desc, elig_txt, fin_txt) if x) or tit

        val_fin: float | None = None
        raw_val = it.get("valor")
        if raw_val not in (None, "", 0):
            try:
                num_v = float(str(raw_val).replace(",", "."))
                if num_v > 0:
                    val_fin = num_v
            except ValueError:
                pass
        if val_fin is None:
            val_fin = parse_money_text(full_txt, pais_origem="Brasil")

        pub = parse_date_safe(str(it.get("data_publicacao") or "").split(" ")[0])
        ab = parse_date_safe(str(it.get("data_inicio_submissao") or "").split(" ")[0])
        dl = parse_date_safe(str(it.get("data_fim_submissao") or "").split(" ")[0])

        cron_list = it.get("cronograma") if isinstance(it.get("cronograma"), list) else []
        prazo_trecho: str | None = None
        proximo_corte: str | None = None
        future_cuts: list[str] = []
        for cr in cron_list:
            cdesc = normalize_ws(cr.get("descricao") or "")
            ctipo = normalize_ws(cr.get("tipo") or "")
            cdata = normalize_ws(cr.get("data_e_hora") or "")
            if not cdata:
                continue
            d_cr = parse_date_safe(cdata.split(" - ")[-1].strip())
            if "fim" in ctipo.lower() or "submiss" in cdesc.lower() or "entrada" in cdesc.lower():
                if d_cr and d_cr >= today:
                    future_cuts.append(d_cr.isoformat())
                prazo_trecho = f"{cdesc}: {cdata}".strip(": ")[:240]
        if is_fc and future_cuts:
            proximo_corte = min(future_cuts)
        elif dl and not prazo_trecho:
            prazo_trecho = f"Data final de submissão: {dl.strftime('%d/%m/%Y')}"

        anexos = it.get("anexos") if isinstance(it.get("anexos"), list) else []
        pdf_u = None
        for ax in anexos:
            au = str(ax.get("url_anexo") or "").strip()
            if au.lower().endswith(".pdf"):
                pdf_u = au
                if not ax.get("retificacao"):
                    break

        if val_fin is None and pdf_u:
            ptxt = extract_text_from_pdf_url(pdf_u, max_pages=10)
            if ptxt:
                full_txt = f"{full_txt}\n\n{ptxt[:15000]}"
                val_fin = parse_money_text(ptxt, pais_origem="Brasil")
                if dl is None:
                    dl = extract_submission_deadline_strict(ptxt)

        st_of = "aberto" if st_cham in {"aberta", "fluxo_continuo"} else (
            "em_julgamento" if "analise" in st_cham else (
                "encerrado" if st_cham in {"encerrada", "resultados"} else "desconhecido"
            )
        )
        prazo_tipo_val = "continuo" if is_fc else ("prazo" if dl else "indefinido")
        best_sum = extract_best_summary(raw_desc or full_txt, title=tit, max_chars=700) or raw_desc[:700] or tit

        records.append(make_base_record(
            id_registro=make_id("fapemig", str(it.get("numero") or it.get("id") or slug), tit),
            entidade="FAPEMIG",
            pais_origem="Brasil",
            titulo=tit[:280],
            id_chamada=normalize_ws(it.get("numero") or "") or None,
            descricao_resumida=best_sum[:700],
            descricao_completa=full_txt[:4000],
            elegibilidade=elig_txt[:1500] or None,
            texto_bruto=full_txt[:25000],
            tipo_oportunidade="Fomento a eventos" if "eventos" in tit.lower() else "Fomento à pesquisa",
            instituicao_financiadora="Fundação de Amparo à Pesquisa do Estado de Minas Gerais - FAPEMIG",
            valor_financiado=val_fin,
            data_publicacao=pub.isoformat() if pub else None,
            data_abertura=ab.isoformat() if ab else None,
            data_limite=dl.isoformat() if dl else None,
            fluxo_continuo=1 if is_fc else 0,
            prazo_tipo=prazo_tipo_val,
            proximo_corte=proximo_corte,
            prazo_trecho=prazo_trecho,
            status_oportunidade=st_of,
            status_oficial=st_of,
            link_origem="https://fapemig.br/oportunidades/chamadas-e-editais",
            link_detalhe=det_u,
            link_documento_pdf=pdf_u,
            idioma="pt",
            localidade="Minas Gerais",
            fonte_oficial="fapemig",
        ))
    return {"records": records, "paginas": 1, "state": "sucesso" if records else "vazio_confirmado"}
