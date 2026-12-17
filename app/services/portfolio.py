"""Serviço em cache de portfólio: lê, enriquece, filtra e monta blocos visuais v12 em milissegundos."""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime
from html import escape as html_escape
from typing import Any

from app.db import get_db, read_app_data
from app.db.repository import get_user_categories
from app.domain.adherence import compute_adherence_scores, ensure_nucleus_levels
from app.domain.status import (
    TIPOS_OPORTUNIDADE,
    deadline_band,
    deadline_days_remaining,
    format_br_number,
    format_date_ddmmyyyy,
    parse_date_safe,
    status_display_label,
    status_sort_rank,
    status_today,
    v12_adherence_level,
)
from app.domain.text_search import apply_boolean_search, normalize_text
from app.domain.units import (
    ECO_ORDER,
    FUNDER_GROUPS,
    UNIT_META,
    build_chamadas_abertas_html,
    build_svg_radar_html,
    enrich_opportunities_v12,
    funder_group_from_type,
    infer_funder_type,
    unit_display_name,
    unit_icon_html,
)

_CACHE_LOCK = threading.RLock()
_PORTFOLIO_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_CACHE_TTL_SEC = 180.0


def invalidate_portfolio_cache() -> None:
    with _CACHE_LOCK:
        _PORTFOLIO_CACHE["ts"] = 0.0
        _PORTFOLIO_CACHE["data"] = None


def get_portfolio_snapshot(force: bool = False) -> dict[str, Any]:
    with _CACHE_LOCK:
        now = time.monotonic()
        if not force and _PORTFOLIO_CACHE["data"] is not None and (now - _PORTFOLIO_CACHE["ts"]) < _CACHE_TTL_SEC:
            return _PORTFOLIO_CACHE["data"]

    db = get_db()
    raw = read_app_data(db, only_validated=True)
    opps = ensure_nucleus_levels(raw["opportunities"])
    opps = enrich_opportunities_v12(opps)
    opps = compute_adherence_scores(opps, profile=raw["profile"], history_rows=raw["history"])
    for r in opps:
        if "QuIIN" in (r.get("eco_units") or []):
            tit_norm = normalize_text(r.get("titulo") or "")
            has_tit_q = bool(re.search(r"quantic|quantum", tit_norm))
            floor = 60.0 if has_tit_q else 35.0
            cur = float(r.get("score_aderencia") or 0.0)
            if cur < floor:
                r["score_aderencia"] = floor
                r["aderencia_nivel"] = v12_adherence_level(floor)

    cats = get_user_categories(db)
    tracked_ids = {str(t["id_oportunidade"]) for t in raw["tracked"]}

    last_ts = ""
    for lg in raw["logs"]:
        if lg.get("data_execucao"):
            last_ts = str(lg["data_execucao"])[:10]
            break
    if not last_ts and opps:
        last_ts = max(str(o.get("data_hora_coleta") or "")[:10] for o in opps)
    upd_d = parse_date_safe(last_ts)
    last_upd_str = upd_d.strftime("%d/%m/%Y") if upd_d else status_today().strftime("%d/%m/%Y")

    snapshot = {
        **raw,
        "opportunities": opps,
        "user_categories": cats,
        "tracked_ids": tracked_ids,
        "last_update_str": last_upd_str,
    }
    with _CACHE_LOCK:
        _PORTFOLIO_CACHE["ts"] = time.monotonic()
        _PORTFOLIO_CACHE["data"] = snapshot
    return snapshot


def _apply_advanced_rows(rows: list[dict[str, Any]], adv: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not adv:
        return rows
    crit_rows = adv.get("rows") or []
    prazo = str(adv.get("prazo") or "").strip()
    de = parse_date_safe(adv.get("de"))
    ate = parse_date_safe(adv.get("ate"))
    today = status_today()

    out = rows
    if crit_rows:
        kept = []
        for r in out:
            res = None
            for cr in crit_rows:
                vals = [normalize_text(v) for v in (cr.get("v") or []) if str(v or "").strip()]
                if not vals:
                    continue
                field = cr.get("f") or "all"
                if field == "titulo":
                    hay = normalize_text(r.get("titulo"))
                elif field == "entidade":
                    hay = normalize_text(f"{r.get('entidade_std')} {r.get('entidade')}")
                elif field == "resumo":
                    hay = normalize_text(f"{r.get('descricao_resumida')} {r.get('area_tematica')} {r.get('palavras_chave')}")
                else:
                    hay = r.get("_search_text") or normalize_text(f"{r.get('titulo')} {r.get('descricao_resumida')}")
                matched = any(v in hay for v in vals)
                if res is None:
                    res = matched
                elif (cr.get("op") or "E").upper() == "OU":
                    res = res or matched
                else:
                    res = res and matched
            if res is None or res:
                kept.append(r)
        out = kept

    if prazo in {"15", "30", "60"}:
        lim = int(prazo)
        out = [
            r for r in out
            if (rem := deadline_days_remaining(r.get("data_limite"), today=today)) is not None and 0 <= rem <= lim
        ]
    elif prazo == "per" and (de or ate):
        filtered = []
        for r in out:
            d = parse_date_safe(r.get("data_limite"))
            if d is None:
                continue
            if de and d < de:
                continue
            if ate and d > ate:
                continue
            filtered.append(r)
        out = filtered
    return out


def filter_opportunities(snapshot: dict[str, Any], params: dict[str, Any]) -> list[dict[str, Any]]:
    rows = list(snapshot["opportunities"])
    tracked_ids: set[str] = snapshot["tracked_ids"]

    q = str(params.get("search_query") or "").strip()
    if q:
        rows = apply_boolean_search(rows, q)

    campus = str(params.get("filter_campus") or "").strip()
    if campus:
        c_key = "Park" if campus == "Sede e Park" else campus
        rows = [r for r in rows if c_key in (r.get("eco_units") or [])]

    funder = str(params.get("filter_funder") or "").strip()
    if funder:
        rows = [r for r in rows if str(r.get("entidade_std") or "") == funder]

    status = str(params.get("filter_status") or "").strip()
    if status == "aberto":
        rows = [r for r in rows if r.get("derived_status") in {"aberto", "encerrando"}]
    elif status:
        rows = [r for r in rows if r.get("derived_status") == status]

    tipo = str(params.get("filter_type") or "").strip()
    if tipo:
        rows = [r for r in rows if str(r.get("tipo_oportunidade") or "") == tipo]

    cat_pesq = str(params.get("filter_cat_pesq") or "").strip()
    if cat_pesq:
        rows = [r for r in rows if str(r.get("categoria_pesquisa") or "") == cat_pesq]

    reg = str(params.get("region_filter") or "").strip()
    if reg == "BA":
        rows = [r for r in rows if r.get("abrangencia_nivel") == "Bahia"]
    elif reg == "BR":
        rows = [r for r in rows if r.get("abrangencia_nivel") in {"Bahia", "Brasil"}]
    elif reg == "INT":
        rows = [r for r in rows if r.get("abrangencia_nivel") == "Internacional"]

    pm = str(params.get("filter_period_month") or "todos")
    py = str(params.get("filter_period_year") or "todos")
    if pm != "todos" or py != "todos":
        period_rows = []
        for r in rows:
            d = parse_date_safe(r.get("data_limite"))
            if d is None:
                continue
            if py != "todos" and str(d.year) != py:
                continue
            if pm != "todos" and f"{d.month:02d}" != pm:
                continue
            period_rows.append(r)
        rows = period_rows

    if params.get("only_tracked"):
        rows = [r for r in rows if str(r.get("id_registro")) in tracked_ids]

    rows = _apply_advanced_rows(rows, params.get("adv_payload"))

    rows.sort(
        key=lambda r: (
            status_sort_rank(r.get("derived_status")),
            parse_date_safe(r.get("data_limite")) or date(2099, 12, 31),
            -float(r.get("score_aderencia") or 0),
        )
    )
    return rows


def filter_unit_opportunities(
    snapshot: dict[str, Any],
    unit: str,
    eixo: str = "",
    level: str = "ms",
    base_params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    rows = filter_opportunities(snapshot, base_params or {}) if base_params else list(snapshot["opportunities"])
    rows = [r for r in rows if unit in (r.get("eco_units") or [])]

    if level == "ms":
        rows = [r for r in rows if v12_adherence_level(r.get("score_aderencia"), r.get("aderencia_nivel")) in {"Média", "Alta", "Muito alta"}]
    elif level in {"Muito alta", "Alta", "Média", "Baixa"}:
        rows = [r for r in rows if v12_adherence_level(r.get("score_aderencia"), r.get("aderencia_nivel")) == level]

    eixo_clean = str(eixo or "").strip()
    if eixo_clean:
        meta = UNIT_META.get(unit, {})
        eixos_map = meta.get("eixos") or {}
        pat_str = eixos_map.get(eixo_clean) or re.escape(normalize_text(eixo_clean))
        rx = re.compile(pat_str, re.IGNORECASE)
        rows = [r for r in rows if rx.search(r.get("_search_text") or normalize_text(r.get("titulo")))]

    return rows


def build_overview_payload(snapshot: dict[str, Any], vf_band: str = "", vf_abr: str = "") -> dict[str, Any]:
    opps = snapshot["opportunities"]
    open_opps = [r for r in opps if r.get("derived_status") in {"aberto", "encerrando"}]
    open_elig = [
        r for r in open_opps
        if not r.get("tipo_contratacao_servico")
        and r.get("elegivel", True)
        and (r.get("eco_units") or [])
    ]
    urgent_cnt = sum(
        1
        for r in open_opps
        if (d := deadline_days_remaining(r.get("data_limite"))) is not None and 0 <= d <= 14
    )
    all_open_cnt = len(open_opps)
    fin_cnt = len({str(r.get("entidade_std") or "") for r in opps if r.get("entidade_std")})
    vals_brl = [
        float(r["valor_brl"])
        for r in open_opps
        if isinstance(r.get("valor_brl"), (int, float)) and r["valor_brl"] > 0
    ]
    total_brl = round(sum(vals_brl), 2) if vals_brl else 0.0
    total_brl_display = f"R$ {format_br_number(total_brl, digits=2)}" if vals_brl else "Não informado"

    ticker_items = []
    for r in sorted(open_elig, key=lambda x: parse_date_safe(x.get("data_limite")) or date(2099, 12, 31))[:40]:
        tit = str(r.get("titulo") or "")
        tit_cut = (tit[:75].rstrip() + "...") if len(tit) > 78 else tit
        dl_s = format_date_ddmmyyyy(r.get("data_limite"))
        dl_short = dl_s[:5] if dl_s != "Não informado" and len(dl_s) >= 5 else "a definir"
        ticker_items.append({
            "id": r.get("id_registro"),
            "titulo": tit_cut,
            "entidade": r.get("entidade_std") or "",
            "prazo": dl_s,
            "prazo_short": dl_short,
        })

    return {
        "kpis": {
            "total": len(opps),
            "abertas": all_open_cnt,
            "urgentes": urgent_cnt,
            "fontes": len(snapshot["sources"]) or fin_cnt,
            "financiadores": fin_cnt,
            "valor_total_brl": total_brl,
            "valor_total_display": total_brl_display,
            "valor_total_count": len(vals_brl),
            "last_update": snapshot["last_update_str"],
        },
        "radar_svg_html": build_svg_radar_html(open_elig, vf_band=vf_band, vf_abr=vf_abr),
        "chamadas_html": build_chamadas_abertas_html(open_elig, vf_band=vf_band, vf_abr=vf_abr),
        "ticker_items": ticker_items,
    }


def build_financiadores_payload(snapshot: dict[str, Any], view_mode: str = "b", active_grp: str = "") -> dict[str, Any]:
    opps = snapshot["opportunities"]
    open_opps = [r for r in opps if r.get("derived_status") in {"aberto", "encerrando"}]

    by_funder: dict[str, dict[str, Any]] = {}
    for r in opps:
        name = str(r.get("entidade_std") or "Não informado")
        if name not in by_funder:
            tp = infer_funder_type(name, str(r.get("pais_origem") or "Brasil"))
            grp = funder_group_from_type(tp)
            by_funder[name] = {
                "entidade": name,
                "pais": str(r.get("pais_origem") or "Brasil"),
                "tipo": tp,
                "group": grp["group"],
                "color": grp["color"],
                "bg": grp["bg"],
                "total": 0,
                "abertas": 0,
                "elegiveis": 0,
                "urgentes": 0,
            }
        entry = by_funder[name]
        entry["total"] += 1
        if r.get("derived_status") in {"aberto", "encerrando"}:
            entry["abertas"] += 1
            if r.get("elegivel", True) and not r.get("tipo_contratacao_servico"):
                entry["elegiveis"] += 1
            if deadline_band(r.get("data_limite"), r.get("derived_status")) == "u":
                entry["urgentes"] += 1

    items = sorted(by_funder.values(), key=lambda x: (-x["abertas"], -x["total"], x["entidade"]))
    if active_grp:
        items = [x for x in items if x["group"] == active_grp]

    group_counts = {g: 0 for g in FUNDER_GROUPS}
    for x in by_funder.values():
        group_counts[x["group"]] = group_counts.get(x["group"], 0) + 1

    return {
        "items": items,
        "group_counts": group_counts,
        "total_open": len(open_opps),
        "total_funders": len(by_funder),
        "view_mode": view_mode,
        "active_grp": active_grp,
    }


def build_unit_meta_payload(unit: str) -> dict[str, Any]:
    meta = UNIT_META.get(unit)
    if not meta:
        return {}
    return {
        "unit": unit,
        "short": meta["short"],
        "full": meta["full"],
        "tone": meta["tone"],
        "logo": meta["logo"],
        "eixo_label": meta["eixo_label"],
        "table_title": meta["table_title"],
        "eixos": list((meta.get("eixos") or {}).keys()),
        "icon_html": unit_icon_html(unit),
    }


def build_criteria_rows() -> list[dict[str, str]]:
    return [
        {"unidade": unit_display_name(u), "eixos": ", ".join((UNIT_META[u]["eixos"] or {}).keys()), "regra": f"Pontuação >= 30% no núcleo ou correspondência direta com os eixos de {UNIT_META[u]['short']}."}
        for u in ECO_ORDER
    ]
