"""Rotas de consulta, filtros, radar SVG, financiadores, detalhe e acompanhamento."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth.rbac import log_user_access
from app.db import delete_tracked_opportunity, get_db, list_eventos, save_search_record, track_opportunity
from app.domain.status import (
    TIPOS_OPORTUNIDADE,
    deadline_band,
    format_date_ddmmyyyy,
    objeto_financiamento_curto,
    status_display_label,
    v12_adherence_level,
)
from app.domain.units import ECO_ORDER, UNIT_META, build_detail_drawer_html, format_br_number
from app.services.ai_client import needs_pt_translation, translate_text_pt
from app.services.fx import get_fx_rates
from app.services.portfolio import (
    build_criteria_rows,
    build_financiadores_payload,
    build_overview_payload,
    build_unit_meta_payload,
    filter_opportunities,
    filter_unit_opportunities,
    get_portfolio_snapshot,
    invalidate_portfolio_cache,
)
from app.routes.deps import require_user

router = APIRouter(prefix="/api", tags=["data"])


class OppQueryReq(BaseModel):
    search_query: str = ""
    filter_campus: str = ""
    filter_funder: str = ""
    filter_status: str = "aberto"
    filter_type: str = ""
    filter_cat_pesq: str = ""
    region_filter: str = ""
    filter_period_month: str = "todos"
    filter_period_year: str = "todos"
    only_tracked: bool = False
    adv_payload: dict[str, Any] | None = None
    record_history: bool = False


class UnitQueryReq(OppQueryReq):
    unit: str = "Mar"
    eixo: str = ""
    level: str = "ms"


def _serialize_table_row(row: dict[str, Any], tracked_ids: set[str]) -> dict[str, Any]:
    sc = row.get("score_aderencia") or 0
    return {
        "id_registro": row.get("id_registro"),
        "titulo": row.get("titulo") or "",
        "entidade": row.get("entidade_std") or row.get("entidade") or "",
        "tipo_oportunidade": row.get("tipo_oportunidade") or "",
        "abrangencia": row.get("abrangencia_display") or "",
        "abrangencia_nivel": row.get("abrangencia_nivel") or "Brasil",
        "categoria_pesquisa": row.get("categoria_pesquisa") or "",
        "data_limite": row.get("data_limite") or "",
        "data_limite_fmt": format_date_ddmmyyyy(row.get("data_limite")),
        "fluxo_continuo": bool(row.get("fluxo_continuo")),
        "prazo_tipo": str(row.get("prazo_tipo") or ("continuo" if row.get("fluxo_continuo") else ("prazo" if row.get("data_limite") else "indefinido"))),
        "proximo_corte": str(row.get("proximo_corte") or ""),
        "proximo_corte_fmt": format_date_ddmmyyyy(row.get("proximo_corte")) if row.get("proximo_corte") else "",
        "prazo_trecho": str(row.get("prazo_trecho") or ""),
        "band": deadline_band(row.get("data_limite"), row.get("derived_status")),
        "valor_brl": row.get("valor_brl"),
        "valor_display": row.get("valor_display") or "Não informado",
        "valor_original_display": row.get("valor_original_display") or "",
        "fx_date": row.get("fx_date") or "",
        "eco_units": row.get("eco_units") or [],
        "score_aderencia": round(float(sc)),
        "aderencia_nivel": v12_adherence_level(sc, row.get("aderencia_nivel")),
        "derived_status": row.get("derived_status") or "desconhecido",
        "status_label": status_display_label(row.get("derived_status")),
        "objeto_curto": objeto_financiamento_curto(row.get("objeto_display") or row.get("descricao_resumida")),
        "is_tracked": str(row.get("id_registro")) in tracked_ids,
        "link_url": row.get("link_detalhe") or row.get("link_origem") or "",
        "search_text": row.get("_search_text") or "",
    }


@router.get("/bootstrap")
def bootstrap(force: bool = False, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot(force=force)
    opps = snap["opportunities"]

    funders = sorted({str(r.get("entidade_std") or "") for r in opps if r.get("entidade_std")})
    custom_op = [c["nome"] for c in snap["user_categories"] if c["tipo"] == "oportunidade"]
    custom_pesq = [c["nome"] for c in snap["user_categories"] if c["tipo"] == "pesquisa"]
    tipos = list(dict.fromkeys(list(TIPOS_OPORTUNIDADE) + custom_op))
    cat_pesq = list(dict.fromkeys([
        "Financiamento de atividades acadêmicas",
        "Colaboração internacional em projetos de pesquisa",
        "Contratação de serviço",
        *custom_pesq,
    ]))

    years = sorted({str(r.get("data_limite") or "")[:4] for r in opps if str(r.get("data_limite") or "")[:4].isdigit()})
    overview = build_overview_payload(snap)

    return {
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
            "cargo": user.get("cargo"),
            "role_label": user.get("role_label"),
            "is_dev_diretoria": user.get("is_dev_diretoria"),
            "is_developer": user.get("is_developer"),
        },
        "filters": {
            "eco_order": list(ECO_ORDER),
            "funders": funders,
            "tipos": tipos,
            "cat_pesq": cat_pesq,
            "years": years,
        },
        "overview": overview,
        "tracked_count": len(snap["tracked_ids"]),
        "categories": snap["user_categories"],
        "criteria_rows": build_criteria_rows(),
        "fx": get_fx_rates(),
        "unit_metas": {u: build_unit_meta_payload(u) for u in ECO_ORDER},
        "all_opportunities": [_serialize_table_row(r, snap["tracked_ids"]) for r in opps],
    }


@router.post("/opportunities/query")
def query_opportunities(body: OppQueryReq, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    if body.record_history and body.search_query.strip():
        save_search_record(get_db(), body.search_query.strip(), "{}")
    rows = filter_opportunities(snap, body.model_dump())
    tracked_ids = snap["tracked_ids"]

    abertas = sum(1 for r in rows if r.get("derived_status") in {"aberto", "encerrando"})
    urgentes = sum(1 for r in rows if deadline_band(r.get("data_limite"), r.get("derived_status")) == "u")
    financiadores = len({str(r.get("entidade_std") or "") for r in rows if r.get("entidade_std")})
    vals_brl = [
        float(r["valor_brl"])
        for r in rows
        if isinstance(r.get("valor_brl"), (int, float)) and r["valor_brl"] > 0
    ]
    valor_total_brl = round(sum(vals_brl), 2) if vals_brl else 0.0
    valor_total_display = f"R$ {format_br_number(valor_total_brl, digits=2)}"

    return {
        "kpis": {
            "total": len(rows),
            "abertas": abertas,
            "valor_total_brl": valor_total_brl,
            "valor_total_display": valor_total_display,
            "urgentes": urgentes,
            "financiadores": financiadores,
            "acompanhadas": len(tracked_ids),
        },
        "rows": [_serialize_table_row(r, tracked_ids) for r in rows],
    }


@router.post("/opportunities/unit-query")
def query_unit_opportunities(body: UnitQueryReq, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    if body.unit not in UNIT_META:
        raise HTTPException(status_code=404, detail="Unidade não encontrada.")
    rows = filter_unit_opportunities(snap, body.unit, eixo=body.eixo, level=body.level, base_params=body.model_dump())
    tracked_ids = snap["tracked_ids"]
    return {
        "meta": build_unit_meta_payload(body.unit),
        "count": len(rows),
        "rows": [_serialize_table_row(r, tracked_ids) for r in rows],
    }


@router.get("/eventos")
def get_public_eventos(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return {"items": list_eventos(get_db())}


@router.get("/radar")
def get_radar(band: str = "", abr: str = "", user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    return build_overview_payload(snap, vf_band=band, vf_abr=abr)


@router.get("/financiadores")
def get_financiadores(view: str = "b", grp: str = "", user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    return build_financiadores_payload(snap, view_mode=view, active_grp=grp)


@router.get("/detail/{id_registro}")
def get_detail(id_registro: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    row = next((r for r in snap["opportunities"] if str(r.get("id_registro")) == id_registro), None)
    db = get_db()
    if not row:
        # Tenta resolver por alias (quando a coleta/limpeza unificou IDs enquanto a aba estava aberta)
        try:
            al = db.query("SELECT canonical_id, id_novo FROM id_aliases WHERE id_antigo = ? LIMIT 1", [id_registro])
            if al:
                canon = str(al[0].get("canonical_id") or al[0].get("id_novo") or "")
                if canon:
                    row = next((r for r in snap["opportunities"] if str(r.get("id_registro")) == canon), None)
                    id_registro = canon
        except Exception:
            pass
    if not row:
        # Fallback direto por PK no banco para não depender do cache de portfólio durante coleta
        try:
            direct = db.query("SELECT * FROM oportunidades WHERE id_registro = ? LIMIT 1", [id_registro])
            if direct:
                from app.domain.adherence import compute_adherence_scores, ensure_nucleus_levels
                from app.domain.units import enrich_opportunities_v12

                enr = enrich_opportunities_v12(ensure_nucleus_levels(direct))
                enr = compute_adherence_scores(enr, profile=snap.get("profile") or {}, history_rows=snap.get("history") or [])
                row = enr[0]
        except Exception:
            pass
    if not row:
        raise HTTPException(status_code=404, detail="Oportunidade não encontrada (pode ter sido atualizada ou removida pela coleta).")

    obj = str(row.get("objeto_display") or row.get("descricao_resumida") or "").strip()
    if needs_pt_translation(obj, str(row.get("idioma") or "")):
        translated = translate_text_pt(obj)
        if translated and translated != obj:
            row["objeto_display"] = translated
            row["descricao_resumida"] = translated
            row["idioma"] = "pt"
            # Persiste em background para não bloquear a resposta se o Postgres estiver em escrita pelo GitHub Actions
            def _bg_save_pt(rid: str = id_registro, txt_pt: str = translated) -> None:
                try:
                    get_db().execute(
                        "UPDATE oportunidades SET descricao_resumida = ?, idioma = 'pt' WHERE id_registro = ?",
                        [txt_pt, rid],
                    )
                except Exception:
                    pass

            threading.Thread(target=_bg_save_pt, daemon=True).start()

    is_tr = id_registro in snap["tracked_ids"]
    return {
        "id_registro": id_registro,
        "is_tracked": is_tr,
        "html": build_detail_drawer_html(row, is_tracked=is_tr),
        "row": _serialize_table_row(row, snap["tracked_ids"]),
    }


@router.post("/track/{id_registro}")
def toggle_track(id_registro: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    db = get_db()
    snap = get_portfolio_snapshot()
    if id_registro in snap["tracked_ids"]:
        delete_tracked_opportunity(db, id_registro)
        tracked = False
        action = "DESACOMPANHAR_EDITAL"
    else:
        track_opportunity(db, id_registro, status_usuario="acompanhando")
        tracked = True
        action = "ACOMPANHAR_EDITAL"
    log_user_access(db, user, action, id_registro)
    invalidate_portfolio_cache()
    new_snap = get_portfolio_snapshot(force=True)
    return {"tracked": tracked, "tracked_count": len(new_snap["tracked_ids"])}
