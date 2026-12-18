"""Rotas administrativas: buscas salvas, categorias customizadas, coleta de fontes e logs."""
from __future__ import annotations

import json
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth.rbac import get_user_access_logs, log_user_access
from app.collectors.registry import collect_all_sources
from app.config import get_settings
from app.db import add_user_category, delete_user_category, get_db, get_user_categories, mark_saved_search_run, save_named_search
from app.routes.deps import require_full_access, require_user
from app.services.portfolio import get_portfolio_snapshot, invalidate_portfolio_cache

router = APIRouter(prefix="/api", tags=["admin"])

_COLLECT_LOCK = threading.Lock()
_COLLECT_RUNNING = False


class SaveSearchReq(BaseModel):
    nome_busca: str
    query_text: str
    payload_avancado: str = "{}"
    alerta_ativo: bool = False


class CategoryReq(BaseModel):
    tipo: str  # oportunidade | pesquisa
    nome: str


class RunCollectionReq(BaseModel):
    sources: list[str] = []
    max_pages: int = 5
    max_records: int = 20
    use_ai: bool = False
    reset_db: bool = False


@router.get("/saved-searches")
def list_saved_searches(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    return {"items": snap["saved_searches"]}


@router.post("/saved-searches")
def create_saved_search(body: SaveSearchReq, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not body.nome_busca.strip() or not body.query_text.strip():
        raise HTTPException(status_code=400, detail="Informe nome e consulta.")
    db = get_db()
    save_named_search(db, body.nome_busca.strip(), body.query_text.strip(), body.payload_avancado, body.alerta_ativo)
    log_user_access(db, user, "SALVAR_BUSCA", body.nome_busca.strip())
    invalidate_portfolio_cache()
    return {"success": True, "items": get_portfolio_snapshot(force=True)["saved_searches"]}


@router.post("/saved-searches/{search_id}/run")
def run_saved_search(search_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    db = get_db()
    mark_saved_search_run(db, search_id)
    invalidate_portfolio_cache()
    rows = db.query("SELECT * FROM buscas_salvas WHERE id = ?", [search_id])
    if not rows:
        raise HTTPException(status_code=404, detail="Busca salva não encontrada.")
    return {"item": rows[0]}


@router.get("/categories")
def list_categories(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return {"items": get_user_categories(get_db())}


@router.post("/categories")
def create_category(body: CategoryReq, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    db = get_db()
    ok = add_user_category(db, body.tipo, body.nome, criado_por=str(user.get("email") or ""))
    if not ok:
        raise HTTPException(status_code=400, detail="Categoria já existe ou nome inválido.")
    log_user_access(db, user, "ADICIONAR_CATEGORIA", f"{body.tipo}: {body.nome}")
    invalidate_portfolio_cache()
    return {"success": True, "items": get_user_categories(db)}


@router.delete("/categories")
def remove_category(tipo: str, nome: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    db = get_db()
    ok = delete_user_category(db, tipo, nome)
    if not ok:
        raise HTTPException(status_code=404, detail="Categoria customizada não encontrada.")
    log_user_access(db, user, "REMOVER_CATEGORIA", f"{tipo}: {nome}")
    invalidate_portfolio_cache()
    return {"success": True, "items": get_user_categories(db)}


def _build_sources_health(snap: dict[str, Any]) -> dict[str, Any]:
    latest_log: dict[str, dict[str, Any]] = {}
    for lg in snap.get("logs") or []:
        f = str(lg.get("fonte") or "").strip().lower()
        if f and f not in latest_log:
            latest_log[f] = lg

    active_by_src: dict[str, int] = {}
    for o in snap.get("opportunities") or []:
        if o.get("derived_status") in {"aberto", "encerrando", "em_breve"}:
            f = str(o.get("fonte_oficial") or "").strip().lower()
            if f:
                active_by_src[f] = active_by_src.get(f, 0) + 1

    enriched = []
    counts = {"saudaveis": 0, "suspeitas": 0, "com_erro": 0, "vazias": 0}
    for s in snap.get("sources") or []:
        sid = str(s.get("id_fonte") or "").strip().lower()
        lg = latest_log.get(sid) or {}
        st = str(lg.get("status_execucao") or "pendente").strip().lower()
        n_reg = lg.get("n_registros")
        act = active_by_src.get(sid, 0)
        if st == "sucesso":
            counts["saudaveis"] += 1
        elif st == "suspeito":
            counts["suspeitas"] += 1
        elif st == "erro":
            counts["com_erro"] += 1
        elif st == "vazio":
            counts["vazias"] += 1
        enriched.append({
            **s,
            "last_status": st,
            "last_count": int(n_reg) if n_reg is not None else 0,
            "last_msg": str(lg.get("mensagem") or ""),
            "last_run": str(lg.get("data_execucao") or ""),
            "active_count": act,
        })
    return {"sources": enriched, "total": len(enriched), "health_summary": counts}


@router.get("/collect/sources")
def list_sources(user: dict[str, Any] = Depends(require_full_access)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    return _build_sources_health(snap)


@router.get("/sources/health")
def sources_health(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    snap = get_portfolio_snapshot()
    return _build_sources_health(snap)


@router.get("/collect/status")
def collection_status(user: dict[str, Any] = Depends(require_full_access)) -> dict[str, Any]:
    status_file = get_settings()["logs_dir"] / "collection_status.json"
    if status_file.exists():
        try:
            return json.loads(status_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"active": _COLLECT_RUNNING, "phase": "idle", "completed": 0, "total": 0, "current_source": "", "total_saved": 0}


@router.post("/collect/run")
def run_collection(body: RunCollectionReq, user: dict[str, Any] = Depends(require_full_access)) -> dict[str, Any]:
    global _COLLECT_RUNNING
    with _COLLECT_LOCK:
        if _COLLECT_RUNNING:
            return {"started": False, "message": "Já existe uma coleta em andamento."}
        _COLLECT_RUNNING = True

    log_user_access(get_db(), user, "COLETA_MANUAL", f"sources={len(body.sources) or 'todas'} reset={body.reset_db}")

    def _bg() -> None:
        global _COLLECT_RUNNING
        try:
            collect_all_sources(
                get_db(),
                source_ids=body.sources or None,
                max_pages=body.max_pages,
                max_records=body.max_records,
                use_ai=body.use_ai,
                reset_db=body.reset_db,
            )
            invalidate_portfolio_cache()
        finally:
            with _COLLECT_LOCK:
                _COLLECT_RUNNING = False

    threading.Thread(target=_bg, daemon=True).start()
    return {"started": True, "message": "Coleta iniciada em segundo plano."}


@router.get("/logs")
def get_logs(user: dict[str, Any] = Depends(require_full_access)) -> dict[str, Any]:
    db = get_db()
    col_logs = db.query("SELECT * FROM logs_coleta ORDER BY id DESC LIMIT 200")
    access_logs = get_user_access_logs(db, limit=200)
    return {"collection_logs": col_logs, "access_logs": access_logs}
