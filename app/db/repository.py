"""Operações de leitura e escrita no banco (oportunidades, categorias, buscas, logs e métricas)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

from app.db.schema import create_user_categories_table
from app.domain.text_search import normalize_text, sanitize_utf8_text
from app.domain.validation import filter_validated


def read_table(db: Any, table_name: str, order_by: str | None = None) -> list[dict[str, Any]]:
    sql = f"SELECT * FROM {table_name}"
    if order_by:
        sql += f" ORDER BY {order_by}"
    return db.query(sql)


def read_app_data(db: Any, only_validated: bool = True, include_extras: bool = False) -> dict[str, Any]:
    opp_cols = [c for c in db.list_columns("oportunidades") if c != "proveniencia_json"]
    if opp_cols:
        sel_expr = ", ".join(
            ("LEFT(texto_bruto, 4000) AS texto_bruto" if db.is_postgres else "substr(texto_bruto, 1, 4000) AS texto_bruto")
            if c == "texto_bruto"
            else c
            for c in opp_cols
        )
        opp_sql = f"SELECT {sel_expr} FROM oportunidades"
    else:
        opp_sql = "SELECT * FROM oportunidades"

    with db.connect() as conn:
        def _fetch(sql: str) -> list[dict[str, Any]]:
            cur = conn.cursor()
            db._run_sql(cur, sql)
            rows = cur.fetchall()
            if db.is_postgres:
                return [dict(r) for r in rows]
            return [
                dict(zip([col[0] for col in cur.description], row)) if not hasattr(row, "keys") else dict(row)
                for row in rows
            ]

        opps = _fetch(opp_sql)
        if only_validated:
            opps = filter_validated(opps)
        profile_rows = _fetch("SELECT * FROM perfil_usuario WHERE id = 1")
        return {
            "opportunities": opps,
            "sources": _fetch("SELECT * FROM fontes_financiamento ORDER BY id_fonte ASC"),
            "saved_searches": _fetch("SELECT * FROM buscas_salvas ORDER BY id ASC"),
            "tracked": _fetch("SELECT * FROM editais_rastreados ORDER BY updated_at DESC"),
            "profile": profile_rows[0] if profile_rows else {},
            "history": _fetch("SELECT * FROM historico_buscas ORDER BY executed_at DESC LIMIT 50"),
            "collaborators": _fetch("SELECT * FROM colaboradores") if include_extras else [],
            "logs": _fetch("SELECT * FROM logs_coleta ORDER BY id DESC LIMIT 100"),
            "winning_researchers": _fetch("SELECT * FROM pesquisadores_vencedores") if include_extras else [],
            "approved_projects": _fetch("SELECT * FROM projetos_aprovados") if include_extras else [],
            "metrics": _fetch("SELECT * FROM metrics_coleta ORDER BY id DESC LIMIT 500") if include_extras else [],
        }


def upsert_opportunities(
    db: Any,
    rows: list[dict[str, Any]],
    clear_fields: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    if not rows:
        return {"inserted": 0, "updated": 0, "collisions": 0, "failed": 0, "errors": []}

    cols = db.list_columns("oportunidades")
    cols_no_pk = [c for c in cols if c != "id_registro"]
    non_text_cols = {
        "valor", "valor_financiado", "valor_teto_projeto", "pagina_coletada", "fluxo_continuo",
        "data_publicacao", "data_abertura", "data_limite", "data_encerramento", "data_vigencia_fim",
        "data_hora_coleta", "enrichment_at", "validacao_em",
    }
    manual_guard = {"validacao_status", "validacao_motivo", "validacao_evidencia", "validacao_versao", "validacao_em"}

    updates = []
    for cn in cols_no_pk:
        new_expr = f"excluded.{cn}" if cn in non_text_cols else f"NULLIF(excluded.{cn}, '')"
        base_expr = f"COALESCE({new_expr}, oportunidades.{cn})"
        if cn in manual_guard and "validacao_motivo" in cols:
            base_expr = f"CASE WHEN substr(COALESCE(oportunidades.validacao_motivo, ''), 1, 7) = 'manual:' THEN oportunidades.{cn} ELSE {base_expr} END"
        updates.append(f"{cn} = {base_expr}")

    sql_upsert = (
        f"INSERT INTO oportunidades ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
        f"ON CONFLICT(id_registro) DO UPDATE SET {', '.join(updates)}"
    )
    if db.is_postgres:
        # Prepare psycopg named syntax %(col)s cleanly
        from app.db.connection import prepare_pg_sql
        sql_upsert, _ = prepare_pg_sql(sql_upsert)

    existing_ids = {r["id_registro"] for r in db.query("SELECT id_registro FROM oportunidades")}
    inserted = 0
    updated = 0
    collisions = 0
    failed = 0
    errors: list[str] = []

    with db.connect() as conn:
        cur = conn.cursor()
        for raw in rows:
            row: dict[str, Any] = {c: raw.get(c) for c in cols}
            for k, v in list(row.items()):
                if isinstance(v, str):
                    row[k] = sanitize_utf8_text(v)
                elif isinstance(v, bool) and k == "fluxo_continuo":
                    row[k] = 1 if v else 0
                elif v == "":
                    row[k] = None

            if not row.get("hash_deduplicacao"):
                primary_link = "||".join(str(x) for x in (row.get("link_detalhe"), row.get("link_documento_pdf"), row.get("link_origem")) if x)
                hash_input = f"{row.get('entidade') or ''}||{normalize_text(row.get('titulo') or '')}||{primary_link}"
                row["hash_deduplicacao"] = hashlib.md5(hash_input.encode("utf-8", errors="ignore")).hexdigest()

            if not row.get("id_registro"):
                row["id_registro"] = f"auto_{row['hash_deduplicacao'][:16]}"

            was_existing = row["id_registro"] in existing_ids
            cur.execute("SAVEPOINT upsert_row")
            try:
                cur.execute(sql_upsert, row)
                cur.execute("RELEASE SAVEPOINT upsert_row")
                inserted += 1
                if was_existing:
                    updated += 1
                existing_ids.add(row["id_registro"])
            except Exception as exc:
                cur.execute("ROLLBACK TO SAVEPOINT upsert_row")
                cur.execute("RELEASE SAVEPOINT upsert_row")
                msg = str(exc)
                errors.append(f"[{row['id_registro']}] {msg}")
                failed += 1
                if "hash_deduplicacao" in msg.lower() or "unique" in msg.lower():
                    collisions += 1

        if clear_fields:
            for rec_id, field_names in clear_fields.items():
                for cn in field_names:
                    if cn in cols_no_pk:
                        q_sql = f"UPDATE oportunidades SET {cn} = NULL WHERE id_registro = %s" if db.is_postgres else f"UPDATE oportunidades SET {cn} = NULL WHERE id_registro = ?"
                        cur.execute(q_sql, [rec_id])

    return {
        "inserted": inserted,
        "updated": updated,
        "collisions": collisions,
        "failed": failed,
        "errors": errors,
    }


def delete_opportunity_by_id(db: Any, id_registro: str) -> bool:
    rid = str(id_registro or "").strip()
    if not rid:
        return False
    db.execute("DELETE FROM editais_rastreados WHERE id_oportunidade = ?", [rid])
    try:
        db.execute("DELETE FROM id_aliases WHERE canonical_id = ? OR id_antigo = ?", [rid, rid])
    except Exception:
        pass
    return db.execute("DELETE FROM oportunidades WHERE id_registro = ?", [rid]) > 0


def reset_opportunities_db(db: Any) -> int:
    try:
        db.execute("DELETE FROM editais_rastreados")
    except Exception:
        pass
    try:
        db.execute("DELETE FROM id_aliases")
    except Exception:
        pass
    return db.execute("DELETE FROM oportunidades")


def log_collection(
    db: Any,
    fonte: str,
    metodo_coleta: str,
    status_execucao: str,
    mensagem: str,
    n_paginas: int = 0,
    n_registros: int = 0,
    url: str | None = None,
) -> None:
    db.execute(
        "INSERT INTO logs_coleta (fonte, metodo_coleta, status_execucao, mensagem, n_paginas, n_registros, url, data_execucao) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [fonte, metodo_coleta, status_execucao, mensagem, int(n_paginas), int(n_registros), url, datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
    )


def save_search_record(db: Any, query_text: str, filters_json: str = "{}") -> None:
    db.execute(
        "INSERT INTO historico_buscas (query_text, filtros_json, executed_at) VALUES (?, ?, ?)",
        [query_text, filters_json, datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
    )


def save_named_search(
    db: Any,
    nome_busca: str,
    query_text: str,
    payload_avancado: str = "{}",
    alerta_ativo: bool = False,
) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    alerta_val: Any = bool(alerta_ativo) if db.is_postgres else (1 if alerta_ativo else 0)
    db.execute(
        "INSERT INTO buscas_salvas (nome_busca, query_text, payload_avancado, alerta_ativo, created_at, last_run_at) VALUES (?, ?, ?, ?, ?, ?)",
        [nome_busca, query_text, payload_avancado, alerta_val, now, now],
    )


def mark_saved_search_run(db: Any, search_id: int) -> None:
    db.execute("UPDATE buscas_salvas SET last_run_at = ? WHERE id = ?", [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), int(search_id)])


def track_opportunity(db: Any, id_oportunidade: str, status_usuario: str = "avaliar", observacoes: str = "") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "INSERT INTO editais_rastreados (id_oportunidade, status_usuario, observacoes, tracked_at, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(id_oportunidade) DO UPDATE SET status_usuario = excluded.status_usuario, observacoes = excluded.observacoes, updated_at = excluded.updated_at",
        [id_oportunidade, status_usuario, observacoes, now, now],
    )


def delete_tracked_opportunity(db: Any, id_oportunidade: str) -> None:
    db.execute("DELETE FROM editais_rastreados WHERE id_oportunidade = ?", [id_oportunidade])


def get_user_categories(db: Any) -> list[dict[str, Any]]:
    create_user_categories_table(db)
    return db.query("SELECT tipo, nome, criado_por, criado_em FROM categorias_usuario ORDER BY id ASC")


def add_user_category(db: Any, tipo: str, nome: str, criado_por: str = "") -> bool:
    nm = str(nome or "").strip()
    tp = str(tipo or "").strip()
    if not nm or not tp:
        return False
    existing = get_user_categories(db)
    if any(r["tipo"] == tp and r["nome"].strip().lower() == nm.lower() for r in existing):
        return False
    db.execute(
        "INSERT INTO categorias_usuario (tipo, nome, criado_por, criado_em) VALUES (?, ?, ?, ?)",
        [tp, nm, str(criado_por or ""), datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
    )
    return True


def delete_user_category(db: Any, tipo: str, nome: str) -> bool:
    nm = str(nome or "").strip()
    tp = str(tipo or "").strip()
    if not nm or not tp:
        return False
    create_user_categories_table(db)
    return db.execute(
        "DELETE FROM categorias_usuario WHERE tipo = ? AND lower(trim(nome)) = lower(trim(?))",
        [tp, nm],
    ) > 0


def log_metric(db: Any, fonte: str, metric_type: str, value: float, context: dict[str, Any] | None = None) -> None:
    db.execute(
        "INSERT INTO metrics_coleta (fonte, timestamp, metric_type, metric_value, context) VALUES (?, ?, ?, ?, ?)",
        [fonte, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), metric_type, float(value), json.dumps(context or {}, ensure_ascii=False)],
    )


def get_latency_by_source(db: Any, hours: int = 24) -> list[dict[str, Any]]:
    cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    return db.query(
        "SELECT fonte, AVG(metric_value) AS avg_latency, MAX(metric_value) AS max_latency, COUNT(*) AS requests "
        "FROM metrics_coleta WHERE metric_type = 'scrape_latency' AND timestamp >= ? GROUP BY fonte ORDER BY avg_latency DESC",
        [cutoff],
    )


def get_block_rate(db: Any, hours: int = 24) -> list[dict[str, Any]]:
    cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = db.query(
        "SELECT fonte, status_execucao, COUNT(*) AS cnt FROM logs_coleta WHERE data_execucao >= ? GROUP BY fonte, status_execucao",
        [cutoff],
    )
    summary: dict[str, dict[str, Any]] = {}
    for r in rows:
        f = r["fonte"]
        entry = summary.setdefault(f, {"fonte": f, "total_runs": 0, "blocked_or_error": 0, "block_rate_pct": 0.0})
        cnt = int(r["cnt"])
        entry["total_runs"] += cnt
        if str(r["status_execucao"] or "").lower() in {"bloqueado", "erro", "erro_rede", "erro_tls", "bloqueio"}:
            entry["blocked_or_error"] += cnt
    for e in summary.values():
        if e["total_runs"] > 0:
            e["block_rate_pct"] = round(100.0 * e["blocked_or_error"] / e["total_runs"], 1)
    return sorted(summary.values(), key=lambda x: x["block_rate_pct"], reverse=True)


def get_ai_provider_usage(db: Any, hours: int = 24) -> list[dict[str, Any]]:
    cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = db.query(
        "SELECT metric_type, metric_value, context FROM metrics_coleta WHERE metric_type IN ('ai_call_success', 'ai_call_failure') AND timestamp >= ?",
        [cutoff],
    )
    stats: dict[str, dict[str, Any]] = {}
    for r in rows:
        ctx = {}
        try:
            ctx = json.loads(r.get("context") or "{}")
        except Exception:
            pass
        prov = ctx.get("provider") or "unknown"
        st = stats.setdefault(prov, {"provider": prov, "calls": 0, "success": 0, "failed": 0})
        st["calls"] += 1
        if r["metric_type"] == "ai_call_success":
            st["success"] += 1
        else:
            st["failed"] += 1
    return sorted(stats.values(), key=lambda x: x["calls"], reverse=True)


def get_collection_throughput(db: Any, hours: int = 24) -> dict[str, int]:
    cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = db.query("SELECT SUM(n_registros) AS total_records FROM logs_coleta WHERE data_execucao >= ?", [cutoff])
    total = int(rows[0]["total_records"] or 0) if rows else 0
    return {"total_records_24h": total}


_EVENTOS_SCHEMA_READY: set[str] = set()


def _ensure_eventos_table(db: Any) -> None:
    cache_key = "pg" if db.is_postgres else f"sqlite:{db.db_path}"
    if cache_key in _EVENTOS_SCHEMA_READY:
        return
    id_col = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"CREATE TABLE IF NOT EXISTS eventos_universidade ("
        f"id {id_col}, nome TEXT NOT NULL, sigla TEXT, area TEXT, assunto TEXT, "
        f"participantes TEXT, modalidade TEXT, instituicao_organizadora TEXT, "
        f"data_evento TEXT, prazo_submissao TEXT, local_evento TEXT, url TEXT, "
        f"descricao TEXT, fonte_url TEXT, criado_por TEXT, atualizado_em TEXT)"
    )
    for col in ("assunto", "participantes", "modalidade", "instituicao_organizadora", "fonte_url"):
        try:
            if db.is_postgres:
                db.execute(f"ALTER TABLE eventos_universidade ADD COLUMN IF NOT EXISTS {col} TEXT")
            else:
                cols = {str(r.get("name") or "") for r in db.query("PRAGMA table_info(eventos_universidade)")}
                if col not in cols:
                    db.execute(f"ALTER TABLE eventos_universidade ADD COLUMN {col} TEXT")
        except Exception:
            pass
    _EVENTOS_SCHEMA_READY.add(cache_key)


def list_eventos(db: Any) -> list[dict[str, Any]]:
    _ensure_eventos_table(db)
    return db.query(
        "SELECT id, nome, sigla, area, assunto, participantes, modalidade, instituicao_organizadora, "
        "data_evento, prazo_submissao, local_evento, url, descricao, fonte_url, criado_por, atualizado_em "
        "FROM eventos_universidade ORDER BY id DESC"
    )


def upsert_evento(db: Any, data: dict[str, Any]) -> int:
    _ensure_eventos_table(db)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ev_id = data.get("id")
    fonte_url = str(data.get("fonte_url") or "").strip() or None
    if not ev_id and fonte_url:
        existing = db.query("SELECT id FROM eventos_universidade WHERE fonte_url = ? LIMIT 1", [fonte_url])
        if existing:
            ev_id = int(existing[0]["id"])
    vals = [
        str(data.get("nome") or "").strip(),
        str(data.get("sigla") or "").strip() or None,
        str(data.get("area") or "").strip() or None,
        str(data.get("assunto") or "").strip() or None,
        str(data.get("participantes") or "").strip() or None,
        str(data.get("modalidade") or "").strip() or None,
        str(data.get("instituicao_organizadora") or "").strip() or None,
        str(data.get("data_evento") or "").strip() or None,
        str(data.get("prazo_submissao") or "").strip() or None,
        str(data.get("local_evento") or "").strip() or None,
        str(data.get("url") or "").strip() or None,
        str(data.get("descricao") or "").strip() or None,
        fonte_url,
        str(data.get("criado_por") or "").strip() or None,
        now,
    ]
    if ev_id:
        db.execute(
            "UPDATE eventos_universidade SET nome = ?, sigla = ?, area = ?, assunto = ?, "
            "participantes = ?, modalidade = ?, instituicao_organizadora = ?, "
            "data_evento = ?, prazo_submissao = ?, local_evento = ?, url = ?, descricao = ?, "
            "fonte_url = ?, criado_por = ?, atualizado_em = ? "
            "WHERE id = ?",
            vals + [int(ev_id)],
        )
        return int(ev_id)
    if db.is_postgres:
        rows = db.query(
            "INSERT INTO eventos_universidade (nome, sigla, area, assunto, participantes, modalidade, instituicao_organizadora, data_evento, prazo_submissao, local_evento, url, descricao, fonte_url, criado_por, atualizado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
            vals,
        )
        return int(rows[0]["id"]) if rows else 0
    db.execute(
        "INSERT INTO eventos_universidade (nome, sigla, area, assunto, participantes, modalidade, instituicao_organizadora, data_evento, prazo_submissao, local_evento, url, descricao, fonte_url, criado_por, atualizado_em) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        vals,
    )
    rows = db.query("SELECT id FROM eventos_universidade ORDER BY id DESC LIMIT 1")
    return int(rows[0]["id"]) if rows else 0


def upsert_tracked_eventos(db: Any, items: list[dict[str, Any]]) -> dict[str, int]:
    """Insere ou atualiza eventos rastreados automaticamente preservando edições manuais de desenvolvedores."""
    _ensure_eventos_table(db)
    saved = 0
    for item in items:
        nome = str(item.get("nome") or "").strip()
        if not nome:
            continue
        fonte_url = str(item.get("fonte_url") or item.get("url") or "").strip()
        existing = (
            db.query("SELECT id, criado_por FROM eventos_universidade WHERE fonte_url = ? LIMIT 1", [fonte_url])
            if fonte_url
            else []
        )
        if existing and existing[0].get("criado_por") not in (None, "", "auto_tracker"):
            # Não sobrescreve eventos editados manualmente por um desenvolvedor
            continue
        payload = dict(item)
        payload["fonte_url"] = fonte_url or None
        payload["criado_por"] = "auto_tracker"
        if existing:
            payload["id"] = int(existing[0]["id"])
        upsert_evento(db, payload)
        saved += 1
    return {"saved": saved}


def delete_evento(db: Any, evento_id: int) -> bool:
    existing = db.query("SELECT id FROM eventos_universidade WHERE id = ?", [int(evento_id)])
    if not existing:
        return False
    db.execute("DELETE FROM eventos_universidade WHERE id = ?", [int(evento_id)])
    return True


def sync_rows_via_supabase_rest(rows: list[dict[str, Any]], batch_size: int = 50) -> int:
    """Envia oportunidades para o Supabase via PostgREST HTTPS (porta 443) quando Postgres direto está bloqueado."""
    if not rows:
        return 0
    import math
    import httpx
    from app.config import get_settings

    settings = get_settings()
    sb_url = settings["supabase_url"].rstrip("/")
    sb_key = settings["supabase_anon_key"]
    if not sb_url or not sb_key:
        return 0

    headers = {
        "apikey": sb_key,
        "Authorization": f"Bearer {sb_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    sent = 0
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(rows), batch_size):
            batch = []
            for row in rows[i : i + batch_size]:
                clean: dict[str, Any] = {}
                for k, v in row.items():
                    if k == "proveniencia_json":
                        continue
                    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                        v = None
                    if k == "fluxo_continuo" and v is not None:
                        v = int(bool(v))
                    clean[k] = v
                batch.append(clean)
            r = client.post(
                f"{sb_url}/rest/v1/oportunidades?on_conflict=id_registro",
                headers=headers,
                json=batch,
            )
            if r.status_code not in {200, 201, 204}:
                raise RuntimeError(f"Supabase REST upsert falhou (HTTP {r.status_code}): {r.text[:250]}")
            sent += len(batch)
    return sent
