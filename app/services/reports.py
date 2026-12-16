"""Geradores de relatórios executivos (3 editais) e boletins v12 (semanal/mensal)."""
from __future__ import annotations

import re
from datetime import date, timedelta
from html import escape as html_escape
from typing import Any

from app.domain.status import (
    TIPOS_OPORTUNIDADE,
    classify_tipo_oportunidade,
    deadline_days_remaining,
    format_date_ddmmyyyy,
    parse_date_safe,
    status_today,
)
from app.domain.units import ECO_ORDER, UNIT_META, enrich_opportunities_v12, unit_display_name, unit_icon_html

_MONTHS_PT_LONG = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)


def format_pt_date_long(d_str: Any, pais: str = "") -> str:
    d = parse_date_safe(d_str)
    if d is None:
        raw = str(d_str or "").strip()
        return raw if raw and raw.lower() not in {"na", "none", "null"} else "Não informado / Fluxo Contínuo"
    return f"{d.day:02d} de {_MONTHS_PT_LONG[d.month - 1]} de {d.year}"


def format_budget_display(val: Any, moeda: str = "BRL", texto: str = "") -> str:
    try:
        num = float(val)
        if num > 0 and num == num:
            m = (moeda or "BRL").strip().upper()
            sym = "US$ " if m == "USD" else ("€ " if m == "EUR" else "R$ ")
            formatted = f"{num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            return sym + formatted
    except (TypeError, ValueError):
        pass
    m_txt = re.search(r"(R\$|US\$|€|\$|EUR|USD)\s*[0-9]{1,3}(?:[.,][0-9]{3})*(?:[.,][0-9]{2})?(?:\s*(?:milhões|milhoes|mil|million|billion|M|B))?", str(texto or ""), re.IGNORECASE)
    if m_txt:
        return m_txt.group(0).strip()
    return "Não informado"


def clean_opportunity_text(txt: Any, max_chars: int = 550) -> str:
    s = re.sub(r"<[^>]+>", " ", str(txt or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if not s or s.lower() in {"na", "none", "null", "resumo não disponível.", "resumo não disponível"}:
        return "Consulte o edital completo através do link oficial de acesso."
    if len(s) > max_chars:
        s = s[: max_chars - 3].rstrip() + "..."
    return s


def generate_single_report_item(row: dict[str, Any], idx: int = 1) -> dict[str, Any]:
    tit = str(row.get("titulo") or "Edital sem título").strip()
    id_chamada = str(row.get("id_chamada") or "").strip()
    entidade = str(row.get("entidade") or row.get("instituicao_financiadora") or "").strip()

    edital_nome = tit
    if id_chamada and id_chamada not in edital_nome:
        edital_nome = f"{id_chamada} {edital_nome}"
    if entidade and entidade not in edital_nome:
        edital_nome = f"{edital_nome} {entidade}"

    tipo_raw = str(row.get("tipo_oportunidade") or "").strip()
    tipo = tipo_raw if tipo_raw in TIPOS_OPORTUNIDADE else classify_tipo_oportunidade(tipo_raw, f"{tit} {row.get('descricao_resumida') or ''}", tit, entidade)

    pais_val = str(row.get("pais_origem") or "").strip()
    if not pais_val:
        comb = f"{tit} {entidade} {row.get('link_origem') or ''}".lower()
        if any(k in comb for k in ("horizon", "eurohpc", "cordis", "união europeia", "uniao europeia", "europa")):
            pais_val = "União Europeia"
        elif "humboldt" in comb:
            pais_val = "Alemanha"
        elif any(k in comb for k in ("doe", "energy.gov", "nsf", "nih", "genesis")):
            pais_val = "Estados Unidos"
        else:
            pais_val = "Brasil"

    pais_fmt = pais_val
    if "união europeia" in pais_val.lower() or "uniao europeia" in pais_val.lower() or "europa" in pais_val.lower():
        if "eurohpc" in entidade.lower():
            pais_fmt = "União Europeia (EuroHPC JU)"
        elif entidade:
            pais_fmt = f"União Europeia ({entidade})"
    elif "alemanha" in pais_val.lower() and "humboldt" in entidade.lower():
        pais_fmt = "Alemanha (Alexander von Humboldt Foundation)"

    fc = row.get("fluxo_continuo")
    is_fluxo = fc in {1, "1", True, "true", "TRUE"}
    prazo_fmt = "Fluxo Contínuo (inscrições permanentemente abertas)" if is_fluxo else format_pt_date_long(row.get("data_limite") or row.get("data_encerramento"), pais_fmt)

    area_raw = str(row.get("area_tematica") or "").strip()
    area = area_raw if area_raw and area_raw.upper() != "NA" else "Multidisciplinar / Inovação Tecnológica"

    resumo_raw = row.get("descricao_resumida") or row.get("descricao_completa") or row.get("texto_bruto") or ""
    resumo = clean_opportunity_text(resumo_raw, max_chars=550)

    orcamento = str(row.get("valor_display") or "").strip()
    if orcamento and orcamento != "Não informado":
        orig_v = str(row.get("valor_original_display") or "").strip()
        if orig_v:
            orcamento = f"{orcamento} ({orig_v})"
    else:
        orcamento = format_budget_display(row.get("valor_financiado"), str(row.get("moeda") or "BRL"), str(row.get("texto_bruto") or resumo_raw))
    link_url = str(row.get("link_detalhe") or row.get("link_origem") or row.get("link_documento_pdf") or "").strip()
    if entidade:
        link_label = entidade
    elif "horizon" in tit.lower() or "eurohpc" in tit.lower():
        link_label = "Horizon HPC"
    elif "cnpq" in tit.lower() or "capes" in tit.lower():
        link_label = "CNPq/CAPES"
    else:
        link_label = "Portal Oficial do Edital"

    try:
        sc_val = round(float(row.get("score_aderencia") or 0))
    except (TypeError, ValueError):
        sc_val = 0

    return {
        "idx": idx,
        "id_registro": str(row.get("id_registro") or f"rec_{idx}"),
        "score": sc_val,
        "edital": edital_nome,
        "tipo": tipo,
        "pais": pais_fmt,
        "prazo": prazo_fmt,
        "area": area,
        "resumo": resumo,
        "orcamento": orcamento,
        "link_url": link_url,
        "link_label": link_label,
    }


def generate_adherence_report(rows: list[dict[str, Any]], max_items: int = 3) -> dict[str, Any]:
    if not rows:
        return {
            "count": 0,
            "items": [],
            "text": "Nenhum edital aberto encontrado para o filtro selecionado.",
            "markdown": "### Nenhum edital aberto encontrado para o filtro selecionado.",
        }

    open_rows = [r for r in rows if str(r.get("derived_status") or "aberto") in {"aberto", "encerrando"}]
    if not open_rows:
        return {
            "count": 0,
            "items": [],
            "text": "Nenhum edital com status 'Aberto' encontrado para o filtro selecionado no momento da geração.",
            "markdown": "### Nenhum edital com status 'Aberto' encontrado para o filtro selecionado.",
        }

    pos_rows = [r for r in open_rows if float(r.get("score_aderencia") or 0) > 0]
    if pos_rows:
        open_rows = pos_rows

    def _sort_key(r: dict[str, Any]) -> tuple[float, date]:
        sc = float(r.get("score_aderencia") or 0)
        dl = parse_date_safe(r.get("data_limite")) or date(2099, 12, 31)
        return (-sc, dl)

    open_rows.sort(key=_sort_key)
    selected = open_rows[:max_items]
    items = [generate_single_report_item(r, idx=i + 1) for i, r in enumerate(selected)]

    text_blocks = []
    md_blocks = []
    for it in items:
        link_str = f"{it['link_label']} ({it['link_url']})" if it["link_url"] and it["link_url"] != "#" else it["link_label"]
        link_md = f"[{it['link_label']}]({it['link_url']})" if it["link_url"] and it["link_url"] != "#" else it["link_label"]
        text_blocks.append(
            f"Edital: {it['edital']}\n\nTipo de oportunidade: {it['tipo']}\n\nPaís de origem: {it['pais']}\n\n"
            f"Prazo limite de submissão: {it['prazo']}\n\nÁrea temática: {it['area']}\n\n"
            f"Resumo: {it['resumo']}\n\nOrçamento estimado: {it['orcamento']}\n\nLink de acesso: {link_str}"
        )
        md_blocks.append(
            f"### {it['edital']}\n\n* **Tipo de oportunidade:** {it['tipo']}\n* **País de origem:** {it['pais']}\n"
            f"* **Prazo limite de submissão:** {it['prazo']}\n* **Área temática:** {it['area']}\n"
            f"* **Orçamento estimado:** {it['orcamento']}\n* **Link de acesso:** {link_md}\n\n**Resumo:**\n{it['resumo']}\n"
        )

    return {
        "count": len(items),
        "items": items,
        "text": "\n\n\n".join(text_blocks),
        "markdown": "\n---\n\n".join(md_blocks),
    }


def get_effective_edital_link(row: dict[str, Any]) -> str:
    ld = str(row.get("link_detalhe") or "").strip()
    lo = str(row.get("link_origem") or "").strip()
    bad = re.compile(r"linkedin\.com|facebook\.com|instagram\.com|youtube\.com|/sobre|/about|/contato", re.IGNORECASE)
    if ld and not bad.search(ld):
        return ld
    if lo and not bad.search(lo):
        return lo
    return ld or lo or "https://www.google.com"


def generate_v12_bulletin(
    enriched_rows: list[dict[str, Any]],
    tipo: str = "sem",
    reference_date: date | None = None,
) -> dict[str, Any]:
    ref = reference_date or status_today()
    t_kind = "men" if tipo == "men" else "sem"
    tit = "Boletim Semanal de Oportunidades" if t_kind == "sem" else "Revisão Mensal de Oportunidades"

    if not enriched_rows:
        return {"title": tit, "count": 0, "opps": [], "markdown": "Nenhuma chamada aberta no período.", "html": "<p>Nenhuma chamada aberta no período.</p>"}

    if "eco_units" not in enriched_rows[0]:
        enriched_rows = enrich_opportunities_v12(enriched_rows)

    open_elig = [
        r for r in enriched_rows
        if r.get("derived_status") in {"aberto", "encerrando"}
        and not r.get("tipo_contratacao_servico")
        and r.get("elegivel", True)
        and (r.get("eco_units") or [])
    ]

    if t_kind == "sem":
        last_monday = ref - timedelta(days=ref.weekday())
        sel = [
            r for r in open_elig
            if (d_cap := parse_date_safe(r.get("data_hora_coleta"))) is not None and d_cap >= last_monday
        ]
        if not sel:
            sel = [
                r for r in open_elig
                if (rem := deadline_days_remaining(r.get("data_limite"), today=ref)) is not None and 0 <= rem <= 45
            ]
            note = "Critério aplicado: chamadas abertas elegíveis com prazo nos próximos 45 dias (nenhuma captura nova desde a segunda-feira anterior)."
        else:
            note = f"Critério aplicado: chamadas abertas elegíveis identificadas ou atualizadas desde {last_monday.strftime('%d/%m/%Y')}."
    else:
        ref_ym = ref.strftime("%Y-%m")
        sel = [
            r for r in open_elig
            if (dl := parse_date_safe(r.get("data_limite"))) is not None and dl.strftime("%Y-%m") == ref_ym
        ]
        if not sel:
            first_next = (ref.replace(day=1) + timedelta(days=32)).replace(day=1)
            next_ym = first_next.strftime("%Y-%m")
            sel = [
                r for r in open_elig
                if (dl := parse_date_safe(r.get("data_limite"))) is not None and dl.strftime("%Y-%m") == next_ym
            ]
            note = f"Consolidado das chamadas abertas com prazo em {first_next.strftime('%m/%Y')}."
        else:
            note = f"Consolidado das chamadas abertas com prazo em {ref.strftime('%m/%Y')}."

    if not sel:
        return {
            "title": tit,
            "count": 0,
            "opps": [],
            "markdown": f"# {tit}\n\nNenhuma chamada elegível encontrada para o período.\n",
            "html": '<p class="ph">Nenhuma chamada elegível encontrada para o período selecionado.</p>',
        }

    md_parts = [f"# {tit}\n\n_{note}_\n"]
    html_parts = []
    for u in ECO_ORDER:
        u_rows = [r for r in sel if (r.get("eco_units") or [None])[0] == u]
        if not u_rows:
            continue
        u_rows.sort(key=lambda r: parse_date_safe(r.get("data_limite")) or date(2099, 12, 31))
        u_name = unit_display_name(u, for_subtab=False)
        u_icon = unit_icon_html(u)
        ideia_pr, ideia_cs = UNIT_META[u]["ideia"]
        pr_fmt = ideia_pr[0].upper() + ideia_pr[1:] if ideia_pr.lower().startswith("projeto") else f"Projeto de {ideia_pr}"
        ideia_txt = f"{pr_fmt}. Consórcio recomendado: {ideia_cs}."
        md_parts.append(f"\n## {u_name}\n")
        cards_html = []
        for r in u_rows:
            obj = r["objeto_display"] if r.get("objeto_extraido") else "Descrição não extraída da fonte. Consulte o edital."
            pz = "Não informado" if parse_date_safe(r.get("data_limite")) is None else format_date_ddmmyyyy(r.get("data_limite"))
            val = r.get("valor_display") or "Não informado"
            eff_url = get_effective_edital_link(r)
            md_parts.append(
                f"\n### {r.get('titulo')}\n{obj}\n\n- **Financiador:** {r.get('entidade_std')}\n"
                f"- **Prazo limite de submissão:** {pz}\n- **Valor:** {val}\n"
                f"- **Ideia de projeto / consórcio:** {ideia_txt}\n- **Link:** {eff_url}\n"
            )
            cards_html.append(
                f'<div class="bcard"><h5><a href="{html_escape(eff_url)}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">{html_escape(str(r.get("titulo") or ""))}</a></h5>'
                f'<p class="ds">{html_escape(obj)}</p>'
                f'<div class="mt"><span><b>Financiador:</b> {html_escape(str(r.get("entidade_std") or ""))}</span>'
                f'<span><b>Prazo limite de submissão:</b> {html_escape(pz)}</span><span><b>Valor:</b> {html_escape(val)}</span></div>'
                f'<div class="id"><b>Ideia de projeto / consórcio:</b> {html_escape(ideia_txt)}</div></div>'
            )
        html_parts.append(f'<div class="bgrp">{u_icon}{html_escape(u_name)}</div>{"".join(cards_html)}')

    note_html = f'<div class="note">{html_escape(note)} Ideias de projeto e consórcio geradas por regra, para discussão com os núcleos. Fonte: Radar da Inovação, NEI/SENAI CIMATEC.</div>'
    return {
        "title": tit,
        "count": len(sel),
        "opps": sel,
        "markdown": "".join(md_parts),
        "html": f'<div style="margin-top:6px">{"".join(html_parts)}{note_html}</div>',
    }
