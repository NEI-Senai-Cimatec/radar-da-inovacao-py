"""Rotas exclusivas do Painel do Desenvolvedor: usuários, cargos, auditoria e CRUD manual de editais."""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth.rbac import canonical_role, get_user_permissions, log_user_access, remove_user_permission, set_user_permission
from app.auth.supabase_client import SupabaseAuthClient
from app.db import delete_evento, delete_opportunity_by_id, get_db, list_eventos, upsert_evento, upsert_opportunities
from app.domain.adherence import derive_campus_from_levels, ensure_nucleus_levels
from app.domain.status import format_date_ddmmyyyy, status_display_label
from app.domain.text_search import normalize_text
from app.routes.deps import require_developer
from app.services.portfolio import get_portfolio_snapshot, invalidate_portfolio_cache

router = APIRouter(prefix="/api/dev", tags=["developer"])


class UpdateRoleReq(BaseModel):
    user_id: str
    cargo: str


class LocalPermReq(BaseModel):
    email: str
    role: str


class EditalCRUDReq(BaseModel):
    id_registro: str | None = None
    titulo: str
    entidade: str
    tipo_oportunidade: str
    status_oficial: str
    pais_origem: str
    localidade: str
    data_limite: str | None = None
    fluxo_continuo: bool = False
    link_detalhe: str
    valor_financiado: float | None = None
    moeda: str = "BRL"
    elegibilidade: str = ""
    area_tematica: str = ""
    palavras_chave: str = ""
    descricao_resumida: str = ""
    auto_adherence: bool = True


@router.get("/users")
def list_users(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    users = sb.dev_list_users(user["access_token"])
    return {"users": users, "configured": sb.is_configured}


@router.post("/users/role")
def update_user_role(body: UpdateRoleReq, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    canon = canonical_role(body.cargo) or "leitor"
    res = sb.dev_update_user_role(user["access_token"], body.user_id, canon)
    if res.get("success"):
        log_user_access(get_db(), user, "ALTERAR_CARGO", f"target={body.user_id} cargo={canon}")
    return res


@router.get("/audit")
def list_audit(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    sb = SupabaseAuthClient()
    return {"logs": sb.dev_list_audit_logs(user["access_token"], limit=150)}


@router.get("/permissions")
def list_local_permissions(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    return {"items": get_user_permissions(get_db())}


@router.post("/permissions")
def save_local_permission(body: LocalPermReq, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    db = get_db()
    ok = set_user_permission(db, body.email, body.role)
    if ok:
        log_user_access(db, user, "PERMISSAO_LOCAL", f"{body.email} -> {body.role}")
    return {"success": ok, "items": get_user_permissions(db)}


@router.delete("/permissions")
def del_local_permission(email: str, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    db = get_db()
    ok = remove_user_permission(db, email)
    return {"success": ok, "items": get_user_permissions(db)}


@router.get("/editais")
def list_dev_editais(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    snap = get_portfolio_snapshot(force=True)
    rows = []
    for r in snap["opportunities"]:
        rows.append({
            "id_registro": r.get("id_registro"),
            "titulo": r.get("titulo") or "",
            "entidade": r.get("entidade_std") or r.get("entidade") or "",
            "tipo_oportunidade": r.get("tipo_oportunidade") or "",
            "status_oficial": r.get("status_oficial") or r.get("derived_status") or "",
            "status_label": status_display_label(r.get("derived_status")),
            "pais_origem": r.get("pais_origem") or "",
            "localidade": r.get("localidade") or "",
            "data_limite": r.get("data_limite") or "",
            "data_limite_fmt": "Fluxo Contínuo" if r.get("fluxo_continuo") else format_date_ddmmyyyy(r.get("data_limite")),
            "fluxo_continuo": bool(r.get("fluxo_continuo")),
            "link_detalhe": r.get("link_detalhe") or r.get("link_origem") or "",
            "valor_financiado": r.get("valor_num") if r.get("valor_num") is not None else r.get("valor_financiado"),
            "moeda": r.get("moeda") or "BRL",
            "elegibilidade": r.get("elegibilidade") or "",
            "area_tematica": r.get("area_tematica") or "",
            "palavras_chave": r.get("palavras_chave") or "",
            "descricao_resumida": r.get("descricao_resumida") or "",
            "campus": r.get("campus") or "",
        })
    rows.sort(key=lambda x: normalize_text(x.get("titulo") or ""))
    return {"items": rows}


@router.post("/editais")
def save_dev_edital(body: EditalCRUDReq, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    missing = [
        lbl for lbl, val in (
            ("Título", body.titulo),
            ("Entidade", body.entidade),
            ("Tipo de oportunidade", body.tipo_oportunidade),
            ("Situação inicial", body.status_oficial),
            ("Localidade", body.localidade),
            ("País de origem", body.pais_origem),
            ("Link do edital", body.link_detalhe),
        )
        if not str(val or "").strip()
    ]
    is_edit = bool(body.id_registro and body.id_registro.strip())
    if not is_edit and not body.fluxo_continuo and not str(body.data_limite or "").strip() and body.status_oficial != "desconhecido":
        missing.append("Data-limite (ou Fluxo contínuo)")
    if missing:
        raise HTTPException(status_code=400, detail=f"Preencha os campos obrigatórios: {', '.join(missing)}.")

    rec_id = body.id_registro.strip() if is_edit else f"manual_{hashlib.md5((body.titulo + body.entidade + datetime.now().isoformat()).encode()).hexdigest()[:12]}"
    dl_val = None if body.fluxo_continuo else (body.data_limite.strip() if body.data_limite else None)

    row: dict[str, Any] = {
        "id_registro": rec_id,
        "titulo": body.titulo.strip(),
        "entidade": body.entidade.strip(),
        "instituicao_financiadora": body.entidade.strip(),
        "tipo_oportunidade": body.tipo_oportunidade.strip(),
        "status_oficial": body.status_oficial.strip(),
        "status_oportunidade": body.status_oficial.strip(),
        "pais_origem": body.pais_origem.strip(),
        "localidade": body.localidade.strip(),
        "data_limite": dl_val,
        "fluxo_continuo": 1 if body.fluxo_continuo else 0,
        "link_detalhe": body.link_detalhe.strip(),
        "link_origem": body.link_detalhe.strip(),
        "valor": body.valor_financiado,
        "valor_financiado": body.valor_financiado,
        "valor_teto_projeto": body.valor_financiado,
        "valor_texto": None,
        "moeda": body.moeda or "BRL",
        "elegibilidade": body.elegibilidade.strip() or None,
        "area_tematica": body.area_tematica.strip() or None,
        "palavras_chave": body.palavras_chave.strip() or None,
        "descricao_resumida": body.descricao_resumida.strip() or None,
        "fonte_oficial": "manual" if not is_edit else None,
        "validacao_status": "validado",
        "validacao_motivo": f"manual:{user.get('email')}",
        "data_hora_coleta": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if not is_edit:
        row["hash_deduplicacao"] = hashlib.md5(f"{row['entidade']}||{normalize_text(row['titulo'])}||{row['link_detalhe']}".encode()).hexdigest()

    clear_fields: dict[str, list[str]] = {}
    if is_edit:
        clr = [k for k in ("data_limite", "valor", "valor_financiado", "valor_teto_projeto", "valor_texto", "elegibilidade", "descricao_resumida") if row[k] is None]
        if clr:
            clear_fields[rec_id] = clr

    if body.auto_adherence:
        row = ensure_nucleus_levels([row])[0]
        row["campus"] = derive_campus_from_levels(row)

    db = get_db()
    up_res = upsert_opportunities(db, [row], clear_fields=clear_fields or None)
    if up_res.get("failed"):
        raise HTTPException(
            status_code=500,
            detail=f"Falha ao salvar edital no banco: {'; '.join(up_res.get('errors') or ['erro desconhecido'])}",
        )
    log_user_access(db, user, "EDITAR_EDITAL" if is_edit else "ADICIONAR_EDITAL", f"{row['titulo']} ({rec_id})")
    invalidate_portfolio_cache()
    return {"success": True, "id_registro": rec_id, "campus": row.get("campus") or "A classificar"}


@router.delete("/editais/{id_registro}")
def delete_dev_edital(id_registro: str, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    db = get_db()
    ok = delete_opportunity_by_id(db, id_registro)
    if not ok:
        raise HTTPException(status_code=404, detail="Edital não encontrado.")
    log_user_access(db, user, "EXCLUIR_EDITAL", id_registro)
    invalidate_portfolio_cache()
    return {"success": True}


class DevEventoReq(BaseModel):
    id: int | None = None
    nome: str
    sigla: str = ""
    area: str = ""
    assunto: str = ""
    participantes: str = ""
    modalidade: str = ""
    instituicao_organizadora: str = ""
    data_evento: str = ""
    prazo_submissao: str = ""
    local_evento: str = ""
    url: str = ""
    descricao: str = ""


@router.get("/eventos")
def list_dev_eventos(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    return {"items": list_eventos(get_db())}


@router.post("/eventos/collect")
def collect_dev_eventos(user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    from app.collectors.events_collector import collect_all_eventos

    db = get_db()
    res = collect_all_eventos(db)
    log_user_access(db, user, "RASTREAR_EVENTOS", f"total={res['total_found']}, salvos={res['saved']}")
    return {"success": True, **res}


@router.post("/eventos")
def save_dev_evento(body: DevEventoReq, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    nome = body.nome.strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome do evento/congresso.")
    db = get_db()
    is_edit = bool(body.id)
    ev_id = upsert_evento(
        db,
        {
            "id": body.id,
            "nome": nome,
            "sigla": body.sigla,
            "area": body.area,
            "assunto": body.assunto,
            "participantes": body.participantes,
            "modalidade": body.modalidade,
            "instituicao_organizadora": body.instituicao_organizadora,
            "data_evento": body.data_evento,
            "prazo_submissao": body.prazo_submissao,
            "local_evento": body.local_evento,
            "url": body.url,
            "descricao": body.descricao,
            "criado_por": user.get("email"),
        },
    )
    log_user_access(db, user, "EDITAR_EVENTO" if is_edit else "ADICIONAR_EVENTO", f"{nome} (id={ev_id})")
    return {"success": True, "id": ev_id}


@router.delete("/eventos/{evento_id}")
def delete_dev_evento(evento_id: int, user: dict[str, Any] = Depends(require_developer)) -> dict[str, Any]:
    db = get_db()
    ok = delete_evento(db, evento_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Evento não encontrado.")
    log_user_access(db, user, "EXCLUIR_EVENTO", str(evento_id))
    return {"success": True}
