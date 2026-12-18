"""Registro central de coletores, orquestração paralela e finalização unificada."""
from __future__ import annotations

from app.services.value_extractor import extract_explicit_funding_value

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from app.collectors.sources.br_cnpq_capes import collect_capes, collect_cnpq
from app.collectors.sources.br_fapesb_secti import collect_fapesb, collect_secti_bahia
from app.collectors.sources.br_federal import collect_aeb, collect_embrapa, collect_embrapii, collect_fab_dcta, collect_sigitec
from app.collectors.sources.br_finep_bndes import collect_bndes, collect_finep, collect_finep_aero
from app.collectors.sources.br_regional import (
    collect_bnb_fundeci,
    collect_bnb_hubine,
    collect_codevasf,
    collect_fapemig,
    collect_faperj,
    collect_fapesp,
    collect_funcap,
    collect_ics,
    collect_pncp_gov,
    collect_sebrae,
    collect_sudene,
)
from app.collectors.sources.eu_portals import collect_erc, collect_esa_solutions, collect_horizon_europe, collect_quantum
from app.collectors.sources.generic import collect_generic_official
from app.collectors.sources.intl_europe_un import collect_daad, collect_humboldt, collect_uk_pact, collect_undp, collect_world_bank
from app.collectors.sources.us_federal import (
    collect_darpa_quantum_benchmarking,
    collect_doe_ascr,
    collect_doe_genesis,
    collect_doe_quantum_genesis,
    collect_grants_gov,
    collect_nasa_sbir,
    collect_neh,
    collect_nsf_cise,
    collect_nsf_international,
    collect_nsf_nqni,
    collect_nsf_qise,
)
from app.config import get_settings
from app.db.repository import cleanup_stale_and_duplicate_opportunities, log_collection, log_metric, reset_opportunities_db, upsert_opportunities
from app.domain.adherence import derive_campus_from_levels, ensure_nucleus_levels
from app.domain.schedule import infer_schedule_metadata
from app.domain.status import derive_status_row
from app.domain.text_search import make_hash, normalize_text
from app.domain.validation import filter_validated, infer_campus_candidates, make_source_diagnostics
from app.services.ai_client import enrich_missing_metadata_with_ai, enrich_records_parallel, translate_records_to_pt_br

CollectorFn = Callable[[dict[str, Any], int, int], dict[str, Any]]

SOURCE_ALIASES = {
    "anp_shell": "sigitec",
}

COLLECTOR_REGISTRY: dict[str, CollectorFn] = {
    "cnpq": collect_cnpq,
    "capes": collect_capes,
    "finep": collect_finep,
    "finep_aero": collect_finep_aero,
    "bndes": collect_bndes,
    "fapesb": collect_fapesb,
    "secti_bahia": collect_secti_bahia,
    "sigitec": collect_sigitec,
    "aeb": collect_aeb,
    "fab_dcta": collect_fab_dcta,
    "embrapa": collect_embrapa,
    "embrapii": collect_embrapii,
    "bnb_fundeci": collect_bnb_fundeci,
    "bnb_hubine": collect_bnb_hubine,
    "funcap": collect_funcap,
    "codevasf": collect_codevasf,
    "sudene": collect_sudene,
    "pncp_gov": collect_pncp_gov,
    "sebrae": collect_sebrae,
    "fapesp": collect_fapesp,
    "faperj": collect_faperj,
    "fapemig": collect_fapemig,
    "ics": collect_ics,
    "uk_pact": collect_uk_pact,
    "horizon_europe": collect_horizon_europe,
    "erc": collect_erc,
    "quantum": collect_quantum,
    "esa_solutions": collect_esa_solutions,
    "undp": collect_undp,
    "daad": collect_daad,
    "humboldt": collect_humboldt,
    "world_bank": collect_world_bank,
    "grants_gov": collect_grants_gov,
    "doe_ascr": collect_doe_ascr,
    "doe_quantum_genesis": collect_doe_quantum_genesis,
    "doe_genesis": collect_doe_genesis,
    "nsf_international": collect_nsf_international,
    "nsf_qise": collect_nsf_qise,
    "nsf_cise": collect_nsf_cise,
    "nsf_nqni": collect_nsf_nqni,
    "darpa_quantum_benchmarking": collect_darpa_quantum_benchmarking,
    "nasa_sbir": collect_nasa_sbir,
    "neh": collect_neh,
}


def resolve_source_id(source_id: str) -> str:
    sid = str(source_id or "").strip().lower()
    return SOURCE_ALIASES.get(sid, sid)


def get_collector(source_id: str) -> CollectorFn:
    sid = resolve_source_id(source_id)
    return COLLECTOR_REGISTRY.get(sid, collect_generic_official)


def finalize_records(records: list[dict[str, Any]], fonte_oficial: str | None = None) -> list[dict[str, Any]]:
    if not records:
        return []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    out: list[dict[str, Any]] = []
    for raw in records:
        r = dict(raw)
        if fonte_oficial and not r.get("fonte_oficial"):
            r["fonte_oficial"] = fonte_oficial
        r["data_hora_coleta"] = r.get("data_hora_coleta") or now_str
        r["validacao_status"] = r.get("validacao_status") or "validado"
        st, dl = derive_status_row(r)
        r["status_oportunidade"] = st
        if dl and not r.get("data_limite"):
            r["data_limite"] = dl
        sched_meta = infer_schedule_metadata(r)
        if not r.get("prazo_tipo"):
            r["prazo_tipo"] = sched_meta["prazo_tipo"]
        if not r.get("proximo_corte") and sched_meta.get("proximo_corte"):
            r["proximo_corte"] = sched_meta["proximo_corte"]
        if not r.get("prazo_trecho") and sched_meta.get("prazo_trecho"):
            r["prazo_trecho"] = sched_meta["prazo_trecho"]
        if r.get("prazo_tipo") == "continuo" and not r.get("fluxo_continuo"):
            r["fluxo_continuo"] = 1
        if not r.get("hash_deduplicacao"):
            r["hash_deduplicacao"] = make_hash(r.get("entidade"), normalize_text(r.get("titulo")), r.get("link_detalhe") or r.get("link_origem"))
        if not r.get("id_registro"):
            r["id_registro"] = f"{r.get('fonte_oficial') or 'op'}_{r['hash_deduplicacao'][:16]}"
        out.append(r)

    out = filter_validated(out)
    out = ensure_nucleus_levels(out)
    for r in out:
        if not r.get("valor_financiado") and not r.get("valor_teto_projeto"):
            val_hit = extract_explicit_funding_value(r)
            if val_hit:
                r["valor_financiado"], r["moeda"], _ = val_hit
        if not r.get("campus"):
            r["campus"] = derive_campus_from_levels(r)
            if not r["campus"]:
                cands = infer_campus_candidates(r.get("titulo") or "", r.get("descricao_resumida") or "")
                if cands:
                    r["campus"] = "; ".join(c["campus"] for c in cands)
    return out


def collect_source(source_row: dict[str, Any], max_pages: int = 5, max_records: int = 20, use_ai: bool = False) -> dict[str, Any]:
    sid = resolve_source_id(source_row.get("id_fonte") or "")
    eff_max = 100 if sid in {"horizon_europe", "erc", "quantum"} else max_records
    fn = get_collector(sid)
    t0 = time.monotonic()
    try:
        res = fn(source_row, max_pages, eff_max)
        recs = finalize_records(res.get("records") or [], fonte_oficial=sid)
        if recs and not os.getenv("PYTEST_CURRENT_TEST") and os.getenv("AI_EXTRACT_FIELDS", "true").lower() != "false":
            recs = enrich_missing_metadata_with_ai(recs)
            for idx_r, r_item in enumerate(recs):
                st_new, dl_new = derive_status_row(r_item)
                r_item["status_oportunidade"] = st_new
                if dl_new and not r_item.get("data_limite"):
                    r_item["data_limite"] = dl_new
        if recs and (use_ai or os.getenv("AI_VERIFY_METADATA", "").lower() == "true"):
            recs = enrich_records_parallel(recs, use_ai=use_ai)
        if recs:
            recs = translate_records_to_pt_br(recs)
        lat = round(time.monotonic() - t0, 2)
        state = res.get("state") or ("sucesso" if recs else "vazio_confirmado")
        return {
            "source_id": sid,
            "records": recs,
            "paginas": int(res.get("paginas") or 0),
            "latency": lat,
            "diagnostics": make_source_diagnostics(
                state=state,
                n_candidatos=len(recs),
                n_aceitos=len(recs),
                latencia_s=lat,
                mensagem=res.get("mensagem"),
                paginas=int(res.get("paginas") or 0),
            ),
        }
    except Exception as exc:
        lat = round(time.monotonic() - t0, 2)
        return {
            "source_id": sid,
            "records": [],
            "paginas": 0,
            "latency": lat,
            "error": str(exc),
            "diagnostics": make_source_diagnostics(state="erro_parser", latencia_s=lat, mensagem=str(exc)),
        }


def collect_all_sources(
    db: Any,
    source_ids: list[str] | None = None,
    max_pages: int = 5,
    max_records: int = 20,
    use_ai: bool = False,
    reset_db: bool = False,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    logs_dir: Path = settings["logs_dir"]
    logs_dir.mkdir(parents=True, exist_ok=True)
    status_file = logs_dir / "collection_status.json"

    all_sources = db.query("SELECT * FROM fontes_financiamento ORDER BY id_fonte ASC")
    if source_ids:
        target_set = {resolve_source_id(s) for s in source_ids}
        sources = [s for s in all_sources if resolve_source_id(s["id_fonte"]) in target_set]
    else:
        sources = all_sources

    if reset_db:
        reset_opportunities_db(db)

    prev_counts: dict[str, int] = {}
    if not reset_db:
        try:
            avail_opp_cols = set(db.list_columns("oportunidades"))
            excl_clause = "COALESCE(data_exclusao, '') = '' AND " if "data_exclusao" in avail_opp_cols else ""
            for row_cnt in db.query(
                f"SELECT fonte_oficial, COUNT(*) AS n FROM oportunidades "
                f"WHERE {excl_clause}status_oportunidade IN ('aberto', 'encerrando', 'em_breve') "
                "GROUP BY fonte_oficial"
            ):
                if row_cnt.get("fonte_oficial"):
                    prev_counts[str(row_cnt["fonte_oficial"])] = int(row_cnt.get("n") or 0)
        except Exception:
            prev_counts = {}

    total = len(sources)
    workers = max(1, min(settings["scrape_workers"], total or 1))
    completed = 0
    total_saved = 0
    failed_sources: list[dict[str, Any]] = []
    suspect_sources: list[dict[str, Any]] = []
    results_summary: list[dict[str, Any]] = []

    def _write_status(cur_src: str, phase: str) -> None:
        payload = {
            "active": phase != "done",
            "phase": phase,
            "completed": completed,
            "total": total,
            "current_source": cur_src,
            "total_saved": total_saved,
            "failed_count": len(failed_sources),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        status_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if progress_cb:
            progress_cb(payload)

    _write_status("", "starting")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(collect_source, src, max_pages, max_records, use_ai): src
            for src in sources
        }
        for fut in as_completed(future_map):
            src = future_map[fut]
            sid = src["id_fonte"]
            completed += 1
            try:
                out = fut.result(timeout=180)
            except Exception as exc:
                out = {"source_id": sid, "records": [], "paginas": 0, "latency": 0.0, "error": str(exc), "diagnostics": {"state": "erro_rede"}}

            recs = out.get("records") or []
            diag = out.get("diagnostics") or {}
            st = diag.get("state") or "sucesso"
            log_st = "erro" if st in {"erro_rede", "erro_tls", "bloqueio", "erro_parser", "erro_persistencia"} else ("vazio" if not recs else "sucesso")

            if recs:
                up = upsert_opportunities(db, recs)
                total_saved += up["inserted"]
                if not db.is_postgres and not os.getenv("PYTEST_CURRENT_TEST"):
                    try:
                        from app.db.repository import sync_rows_via_supabase_rest
                        sync_rows_via_supabase_rest(recs)
                    except Exception:
                        pass
            if log_st == "erro":
                failed_sources.append({"fonte": sid, "motivo": out.get("error") or diag.get("mensagem") or st})

            msg = out.get("error") or diag.get("mensagem") or f"{len(recs)} oportunidades coletadas"
            prev_active = prev_counts.get(sid, 0)
            if not recs and prev_active > 0:
                if log_st == "vazio":
                    log_st = "suspeito"
                    msg = f"0 editais coletados (havia {prev_active} ativos anteriormente — verificar site oficial)"
                    suspect_sources.append({"fonte": sid, "anteriores": prev_active, "motivo": msg})
                elif log_st == "erro":
                    msg = f"{msg} (havia {prev_active} ativos anteriormente)"
            log_collection(db, sid, src.get("metodo_coleta") or "html", log_st, msg, n_paginas=out.get("paginas", 0), n_registros=len(recs), url=src.get("url_oportunidades"))
            log_metric(db, sid, "scrape_latency", float(out.get("latency") or 0.0))
            results_summary.append({"fonte": sid, "status": log_st, "n_registros": len(recs)})
            _write_status(sid, "collecting")

    cleanup_stats: dict[str, int] = {"deleted_junk": 0, "deleted_duplicates": 0, "total_deleted": 0}
    if source_ids is None:
        try:
            cleanup_stats = cleanup_stale_and_duplicate_opportunities(db)
        except Exception:
            pass

    _write_status("", "done")
    return {
        "total_sources": total,
        "total_saved": total_saved,
        "failed_sources": failed_sources,
        "suspect_sources": suspect_sources,
        "summary": results_summary,
        "cleanup": cleanup_stats,
    }
