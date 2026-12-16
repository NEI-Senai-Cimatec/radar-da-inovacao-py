"""Saneamento retroativo transacional de registros brasileiros (plan / apply / rollback)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from app.domain.validation import VALIDATOR_VERSION, canonical_url, extract_call_id, infer_campus_candidates, SCOPE_DECISION, stable_opportunity_id, validate_opportunity

SANITIZE_BR_SOURCES = ("anp_shell", "sigitec", "bnb_fundeci", "aeb", "bndes", "fab_dcta", "embrapa", "funcap", "bnb_hubine")
SANITIZE_FIXED_METADATA_SOURCES = ("aeb", "fab_dcta", "bnb_fundeci", "embrapa", "anp_shell")
SANITIZE_SWEEP_SOURCES = ("codevasf", "sudene", "pncp_gov", "sebrae", "fapesp", "faperj")
SANITIZE_ARTIFICIAL_DEADLINE_DAYS = {40, 45, 60, 90}
SANITIZE_CLEARABLE_FIELDS = ("elegibilidade", "publico_alvo", "nivel_academico", "modalidade", "area_tematica", "palavras_chave")
SANITIZE_SYNTH_VALUES = {"bnb_fundeci": 8000000.0, "anp_shell": 3500000.0}


def _has_artificial_dates(pub: Any, lim: Any, coleta: Any, fonte: str, scope: set[str]) -> bool:
    if fonte not in scope or not coleta:
        return False
    try:
        dc = datetime.strptime(str(coleta)[:10], "%Y-%m-%d").date()
    except ValueError:
        return False
    dp = None
    dl = None
    try:
        if pub:
            dp = datetime.strptime(str(pub)[:10], "%Y-%m-%d").date()
    except ValueError:
        pass
    try:
        if lim:
            dl = datetime.strptime(str(lim)[:10], "%Y-%m-%d").date()
    except ValueError:
        pass
    pub_art = dp is not None and dp == dc
    lim_art = dl is not None and (dl - dc).days in SANITIZE_ARTIFICIAL_DEADLINE_DAYS
    return (pub_art and lim_art) or (dp is None and lim_art) or (pub_art and dl is None)


def sanitize_br_plan(db: Any, fontes: tuple[str, ...] = SANITIZE_BR_SOURCES, include_sweep: bool = False) -> list[dict[str, Any]]:
    scope = list(dict.fromkeys(list(fontes) + (list(SANITIZE_SWEEP_SOURCES) if include_sweep else [])))
    ph = ", ".join(["?"] * len(scope))
    rows = db.query(f"SELECT * FROM oportunidades WHERE pais_origem = 'Brasil' AND fonte_oficial IN ({ph})", scope)
    if not rows:
        return []
    existing_ids = {r["id_registro"] for r in db.query("SELECT id_registro FROM oportunidades")}
    all_scope = set(SANITIZE_BR_SOURCES) | set(SANITIZE_SWEEP_SOURCES)
    plan: list[dict[str, Any]] = []
    for r in rows:
        fonte = r.get("fonte_oficial") or ""
        manual = str(r.get("validacao_motivo") or "").startswith("manual:")
        val = validate_opportunity(
            titulo=r.get("titulo") or "",
            descricao=r.get("descricao_resumida") or "",
            url=r.get("link_detalhe") or r.get("link_origem") or "",
            fonte_oficial=fonte,
            evidencia_chamada=False,
            id_registro=r.get("id_registro") or "",
        )
        tipo = val["tipo_escopo"]
        dec = SCOPE_DECISION.get(tipo, "revisar")
        depois = r.get("validacao_status") if manual else ("quarentena" if dec in {"quarentena", "rejeitar"} else "a_verificar")
        motivo = (
            r.get("validacao_motivo")
            if manual
            else f"saneamento_br:{'fora_do_escopo_ou_sintetico' if depois == 'quarentena' else 'sem_evidencia_estruturada'};tipo={tipo}"
        )
        limpar: list[str] = []
        if not manual and depois != "quarentena" and _has_artificial_dates(r.get("data_publicacao"), r.get("data_limite"), r.get("data_hora_coleta"), fonte, all_scope):
            limpar.extend(["data_publicacao", "data_limite"])
            if fonte in SANITIZE_FIXED_METADATA_SOURCES:
                limpar.extend(SANITIZE_CLEARABLE_FIELDS)
            sv = SANITIZE_SYNTH_VALUES.get(fonte)
            try:
                if sv is not None and r.get("valor_financiado") is not None and float(r["valor_financiado"]) == sv:
                    limpar.append("valor_financiado")
            except (TypeError, ValueError):
                pass
        novo_id = None
        if not manual and depois != "quarentena" and fonte in {"fab_dcta", "bndes"}:
            cid = extract_call_id(r.get("titulo") or "")
            if cid:
                cand = stable_opportunity_id(fonte, call_id=cid)
                if cand != r["id_registro"] and cand not in existing_ids:
                    novo_id = cand

        mudou = (not manual) and (
            r.get("validacao_status") != depois
            or r.get("validacao_versao") != VALIDATOR_VERSION
            or r.get("tipo_escopo") != tipo
            or bool(limpar)
            or novo_id is not None
        )
        actions = []
        if mudou:
            actions.append(f"estado->{depois}" if r.get("validacao_status") != depois else "revalidar")
            if limpar:
                actions.append("limpar_campos")
            if novo_id:
                actions.append("renomear_id")
        plan.append({
            "id_registro": r["id_registro"],
            "fonte_oficial": fonte,
            "titulo": str(r.get("titulo") or "")[:90],
            "tipo_escopo": tipo,
            "estado_antes": r.get("validacao_status"),
            "estado_depois": depois,
            "motivo": motivo,
            "campos_limpos": ",".join(limpar),
            "novo_id": novo_id,
            "acao": "+".join(actions) if actions else "nenhuma",
        })
    return plan


def sanitize_br_apply(db: Any, plan: list[dict[str, Any]], batch_id: str | None = None) -> dict[str, Any]:
    now = datetime.now()
    bid = batch_id or now.strftime("san_%Y%m%d_%H%M%S")
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    pending = [p for p in plan if p.get("acao") != "nenhuma"]
    if not pending:
        return {"batch_id": bid, "aplicados": 0, "mensagem": "nada a fazer (idempotente)"}

    n_ok = 0
    for p in pending:
        antes_rows = db.query("SELECT * FROM oportunidades WHERE id_registro = ?", [p["id_registro"]])
        if not antes_rows:
            continue
        antes = antes_rows[0]
        sets = ["validacao_status = ?", "validacao_motivo = ?", "validacao_evidencia = ?", "validacao_versao = ?", "validacao_em = ?", "tipo_escopo = ?"]
        params: list[Any] = [p["estado_depois"], p["motivo"], f"{p['titulo']} | {antes.get('link_detalhe') or ''}"[:400], VALIDATOR_VERSION, ts, p["tipo_escopo"]]
        limpos = [c for c in p["campos_limpos"].split(",") if c]
        for cn in limpos:
            sets.append(f"{cn} = NULL")
        if limpos:
            sets.append("status_oportunidade = ?")
            params.append("desconhecido")
            cp = infer_campus_candidates(antes.get("titulo") or "", antes.get("descricao_resumida") or "")
            sets.extend(["campus = ?", "campus_justificativa = ?"])
            params.append("; ".join(c["campus"] for c in cp) if cp else None)
            params.append("Sugestão por regra br-campus-1.0" if cp else None)
        params.append(p["id_registro"])
        db.execute(f"UPDATE oportunidades SET {', '.join(sets)} WHERE id_registro = ?", params)

        depois_id = p["id_registro"]
        if p.get("novo_id"):
            novo_hash = hashlib.blake2b(f"{p['novo_id']}|{canonical_url(antes.get('link_detalhe'))}".encode("utf-8"), digest_size=8).hexdigest()
            db.execute("UPDATE oportunidades SET id_registro = ?, hash_deduplicacao = ? WHERE id_registro = ?", [p["novo_id"], novo_hash, p["id_registro"]])
            db.execute("UPDATE editais_rastreados SET id_oportunidade = ? WHERE id_oportunidade = ?", [p["novo_id"], p["id_registro"]])
            db.execute(
                "INSERT INTO id_aliases (id_antigo, id_novo, motivo, criado_em) VALUES (?, ?, ?, ?) ON CONFLICT(id_antigo) DO UPDATE SET id_novo = excluded.id_novo, motivo = excluded.motivo, criado_em = excluded.criado_em",
                [p["id_registro"], p["novo_id"], f"saneamento:{bid}", ts],
            )
            depois_id = p["novo_id"]
        depois = db.query("SELECT * FROM oportunidades WHERE id_registro = ?", [depois_id])
        db.execute(
            "INSERT INTO saneamento_log (batch_id, id_registro, acao, justificativa, antes_json, depois_json, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [bid, p["id_registro"], p["acao"], p["motivo"], json.dumps(antes, default=str), json.dumps(depois[0] if depois else {}, default=str), ts],
        )
        n_ok += 1
    return {"batch_id": bid, "aplicados": n_ok, "mensagem": f"{n_ok} registro(s) saneado(s) no lote {bid}"}
