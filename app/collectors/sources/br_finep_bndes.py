"""Coletores FINEP, FINEP Aeroespacial e BNDES."""
from __future__ import annotations

import base64
import math
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.collectors.transport import (
    build_scrape_headers,
    extract_candidate_links,
    extract_pdf_links,
    extract_structured_page_text,
    extract_text_from_pdf_url,
    make_base_record,
    make_id,
    parse_money_text,
    safe_request_page,
)
from app.domain.schedule import extract_labeled_events, extract_submission_deadline_strict
from app.domain.status import parse_date_safe, status_today
from app.domain.text_search import normalize_text, normalize_ws


def _finep_get_oauth_token(sample_id: Any) -> str | None:
    try:
        res = safe_request_page(f"https://www.finep.gov.br/e/chamada-publica/222684/{sample_id}", use_browser_fallback=False)
        if not res.get("ok"):
            return None
        m_id = re.search(r"const\s+CLIENT_ID\s*=\s*['\"]([^'\"]+)['\"]", res["html"])
        m_sec = re.search(r"const\s+CLIENT_SECRET\s*=\s*['\"]([^'\"]+)['\"]", res["html"])
        if not m_id or not m_sec:
            return None
        creds = base64.b64encode(f"{m_id.group(1)}:{m_sec.group(1)}".encode()).decode()
        with httpx.Client(timeout=15.0) as client:
            r = client.post(
                "https://www.finep.gov.br/o/oauth2/token",
                headers={"Authorization": f"Basic {creds}", "Content-Type": "application/x-www-form-urlencoded"},
                data={"grant_type": "client_credentials"},
            )
        if r.status_code == 200:
            return r.json().get("access_token")
    except Exception:
        pass
    return None


def _finep_fetch_documents(chamada_id: Any, token: str | None) -> list[dict[str, Any]]:
    if not token:
        return []
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get(
                f"https://www.finep.gov.br/o/c/chamadapublicas/{chamada_id}/documentos?pageSize=500",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
        if r.status_code == 200:
            return r.json().get("items") or []
    except Exception:
        pass
    return []


def collect_finep(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 40) -> dict[str, Any]:
    abertas: list[dict[str, Any]] = []
    pg_count = 0
    for pg in range(1, max_pages + 1):
        url = f"https://www.finep.gov.br/o/c/chamadapublicas?sort=dataDePublicacao:desc&page={pg}&pageSize=250"
        try:
            with httpx.Client(timeout=45.0) as client:
                r = client.get(url, headers=build_scrape_headers(accept="application/json"))
            if r.status_code != 200 or not r.content:
                break
            js = r.json()
        except Exception:
            break
        pg_count += 1
        for it in (js.get("items") or []):
            if str((it.get("situacao") or {}).get("key") or "").lower() == "aberta":
                abertas.append(it)
            if len(abertas) >= max_records:
                break
        total = int(js.get("totalCount") or 0)
        if len(abertas) >= max_records or pg >= max(1, math.ceil(total / 250)):
            break

    token = _finep_get_oauth_token(abertas[0].get("id")) if abertas else None
    records: list[dict[str, Any]] = []

    for it in abertas[:max_records]:
        cid = it.get("id")
        db_id = it.get("databaseId") or cid
        tit = normalize_ws(it.get("titulo") or it.get("nome") or f"FINEP {cid}")
        desc_raw = normalize_ws(re.sub(r"<[^>]+>", " ", str(it.get("descricao") or it.get("resumo") or tit)))
        dl = parse_date_safe(str(it.get("prazoProposto") or "").split("T")[0])
        pub = parse_date_safe(str(it.get("dataDePublicacao") or "").split("T")[0])
        is_fc = bool(re.search(r"fluxo cont[ií]nuo", desc_raw, re.IGNORECASE))
        pdf_url = None
        st_finep = "aberto"

        if dl is None:
            dl = extract_submission_deadline_strict(desc_raw)
        if dl is None and not is_fc and token:
            docs = _finep_fetch_documents(cid, token)
            pdfs = [d for d in docs if str(d.get("linkDownload") or d.get("url") or "").lower().endswith(".pdf")]
            for doc in pdfs[:2]:
                du = doc.get("linkDownload") or doc.get("url")
                if du and not str(du).startswith("http"):
                    du = f"https://www.finep.gov.br{du}"
                if du:
                    pdf_url = pdf_url or du
                    ptxt = extract_text_from_pdf_url(du, max_pages=10)
                    if ptxt:
                        dl_p = extract_submission_deadline_strict(ptxt)
                        if dl_p:
                            dl = dl_p
                            break

        det_url = f"https://www.finep.gov.br/e/chamada-publica/222684/{cid}"
        if dl is None and not is_fc:
            html_res = safe_request_page(f"https://www.finep.gov.br/chamadas-publicas/chamadapublica/{db_id}", use_browser_fallback=False)
            if html_res.get("ok"):
                stxt = extract_structured_page_text(html_res["html"])
                dl = extract_submission_deadline_strict(stxt)
                if "resultado final" in stxt.lower():
                    st_finep = "em_julgamento"
                html_pdfs = extract_pdf_links(html_res["html"], html_res["final_url"])
                if not pdf_url and html_pdfs:
                    pdf_url = html_pdfs[0]

        records.append(make_base_record(
            id_registro=make_id("finep", tit, det_url),
            entidade="FINEP",
            pais_origem="Brasil",
            titulo=tit,
            descricao_resumida=desc_raw[:700] or tit,
            descricao_completa=desc_raw[:4000] or tit,
            tipo_oportunidade=str((it.get("tipoDeOportunidade") or {}).get("name") or "Fomento à pesquisa"),
            area_tematica=str((it.get("temaPrincipal") or {}).get("name") or "") or None,
            publico_alvo="; ".join(str(p.get("name") or "") for p in (it.get("publicoAlvo") or []) if p.get("name")) or None,
            instituicao_financiadora="Financiadora de Estudos e Projetos - FINEP",
            valor_financiado=parse_money_text(desc_raw),
            data_publicacao=pub.isoformat() if pub else None,
            data_limite=dl.isoformat() if dl else None,
            fluxo_continuo=1 if (is_fc and dl is None) else 0,
            status_oportunidade=st_finep if st_finep != "aberto" else ("aberto" if (is_fc or not dl or dl >= status_today()) else "encerrado"),
            status_oficial=st_finep,
            link_origem="https://www.finep.gov.br/oportunidades",
            link_detalhe=det_url,
            link_documento_pdf=pdf_url,
            idioma="pt",
            localidade=str((it.get("regiao") or {}).get("name") or "Brasil"),
            fonte_oficial="finep",
        ))
    return {"records": records, "paginas": pg_count, "state": "sucesso" if records else "vazio_confirmado"}


def collect_finep_aero(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    res = collect_finep(source_row, max_pages=max_pages, max_records=max_records * 2)
    recs = res.get("records") or []
    pat = re.compile(r"aero|espacial|defesa|aviao|satelite|vant|drone|propulsao|radar|tecnologia critica|subvencao", re.IGNORECASE)
    matched = [r for r in recs if pat.search(normalize_text(f"{r.get('titulo') or ''} {r.get('descricao_resumida') or ''} {r.get('palavras_chave') or ''}"))]
    chosen = (matched or recs)[:max_records]
    for r in chosen:
        r["entidade"] = "FINEP Aeroespacial e Defesa"
        r["fonte_oficial"] = "finep_aero"
        r["campus"] = "Aeroespacial"
    return {"records": chosen, "paginas": res.get("paginas", 1), "state": "sucesso" if chosen else "vazio_confirmado"}


def collect_bndes(source_row: dict[str, Any], max_pages: int = 3, max_records: int = 20) -> dict[str, Any]:
    root_url = source_row.get("url_oportunidades") or "https://www.bndes.gov.br/wps/portal/site/home/transparencia/licitacoes-contratos/licitacoes/"
    res = safe_request_page(root_url, use_browser_fallback=True)
    if not res.get("ok"):
        return {"records": [], "paginas": 0, "state": "erro_rede"}

    target_url = None
    for lk in extract_candidate_links(res["html"], root_url):
        if re.search(r"chamadas?\s+p[uú]blicas?\s+para\s+contrata[cç][aã]o\s+de\s+inova", lk["text"], re.IGNORECASE):
            target_url = lk["href"]
            break
    if not target_url:
        return {"records": [], "paginas": 1, "state": "vazio_confirmado"}

    pg = safe_request_page(target_url, use_browser_fallback=True)
    if not pg.get("ok"):
        return {"records": [], "paginas": 1, "state": "erro_rede"}

    soup = BeautifulSoup(pg["html"], "lxml")
    records: list[dict[str, Any]] = []
    secao = ""
    cur_title = ""
    for el in soup.select("h1.tituloConteudoInterna ~ h3, h1.tituloConteudoInterna ~ h4, h1.tituloConteudoInterna ~ p, main h3, main h4, main p"):
        if "grey-text" in (el.get("class") or []):
            break
        txt = normalize_ws(el.get_text(" ", strip=True))
        if not txt:
            continue
        if el.name == "h3":
            secao = txt
            cur_title = ""
        elif el.name == "h4":
            cur_title = txt
        elif el.name == "p" and cur_title:
            a = el.select_one("a[href]")
            det_u = a["href"] if a else target_url
            dl = extract_submission_deadline_strict(txt)
            if dl is None and "worldlabs.org" in det_u:
                wl = safe_request_page(det_u, use_browser_fallback=True)
                if wl.get("ok"):
                    dl = extract_submission_deadline_strict(extract_structured_page_text(wl["html"]))
            closed = bool(re.search(r"j[aá] realizadas?|encerrad|finalizad|closed|homolog", f"{secao} {txt}", re.IGNORECASE))
            records.append(make_base_record(
                id_registro=make_id("bndes", cur_title, det_u),
                entidade="BNDES",
                pais_origem="Brasil",
                titulo=cur_title,
                descricao_resumida=txt[:700],
                tipo_oportunidade="Licitação",
                modalidade="contratacao de solucao inovadora",
                instituicao_financiadora="Banco Nacional de Desenvolvimento Econômico e Social - BNDES",
                data_limite=dl.isoformat() if dl else None,
                status_oportunidade="encerrado" if closed else ("aberto" if (dl and dl >= status_today()) else "desconhecido"),
                status_oficial="encerrado" if closed else "aberto",
                link_origem=target_url,
                link_detalhe=det_u,
                idioma="pt",
                localidade="Brasil",
                fonte_oficial="bndes",
            ))
            cur_title = ""
            if len(records) >= max_records:
                break
    return {"records": records, "paginas": 2, "state": "sucesso" if records else "vazio_confirmado"}
