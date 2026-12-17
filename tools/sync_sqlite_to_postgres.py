"""Sincroniza a base local SQLite (funding_intelligence.sqlite) para PostgreSQL / Supabase.

Uso:
  1) Automático (tenta Postgres direto; se bloqueado por firewall, envia via Supabase REST HTTPS):
     python tools/sync_sqlite_to_postgres.py

  2) Forçar envio via Supabase REST HTTPS (porta 443):
     python tools/sync_sqlite_to_postgres.py --via-rest

  3) Gerando arquivo SQL:
     python tools/sync_sqlite_to_postgres.py --sql-out supabase_sync.sql
"""
from __future__ import annotations

import argparse
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings


def _sql_lit(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val).replace("'", "''")
    return f"'{s}'"


def _clean_row_for_rest(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if k == "proveniencia_json":
            continue
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            v = None
        if k == "fluxo_continuo" and v is not None:
            v = int(bool(v))
        out[k] = v
    return out


def sync_rows_via_supabase_rest(rows: list[dict[str, Any]], batch_size: int = 50) -> int:
    settings = get_settings()
    sb_url = settings["supabase_url"].rstrip("/")
    sb_key = settings["supabase_anon_key"]
    if not sb_url or not sb_key:
        raise RuntimeError("SUPABASE_URL e SUPABASE_ANON_KEY não configurados no .env.")

    headers = {
        "apikey": sb_key,
        "Authorization": f"Bearer {sb_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    sent = 0
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(rows), batch_size):
            batch = [_clean_row_for_rest(r) for r in rows[i : i + batch_size]]
            r = client.post(
                f"{sb_url}/rest/v1/oportunidades?on_conflict=id_registro",
                headers=headers,
                json=batch,
            )
            if r.status_code not in {200, 201, 204}:
                raise RuntimeError(f"Supabase REST upsert falhou (HTTP {r.status_code}): {r.text[:300]}")
            sent += len(batch)
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincroniza oportunidades do SQLite local para o Supabase/PostgreSQL.")
    parser.add_argument("--sqlite", default=str(ROOT / "funding_intelligence.sqlite"), help="Caminho do SQLite local")
    parser.add_argument("--sql-out", default="", help="Se informado, gera arquivo .sql em vez de enviar")
    parser.add_argument("--via-rest", action="store_true", help="Envia direto via Supabase REST HTTPS (porta 443)")
    args = parser.parse_args()

    sconn = sqlite3.connect(args.sqlite)
    sconn.row_factory = sqlite3.Row
    rows = [dict(r) for r in sconn.execute("SELECT * FROM oportunidades").fetchall()]
    if not rows:
        print("Nenhuma oportunidade encontrada no SQLite local.")
        return 1

    cols = list(rows[0].keys())
    col_list = ", ".join(cols)
    upd_cols = [c for c in cols if c != "id_registro"]
    upd_set = ", ".join(f"{c} = EXCLUDED.{c}" for c in upd_cols)

    if args.sql_out:
        out_path = Path(args.sql_out)
        with out_path.open("w", encoding="utf-8") as f:
            f.write("BEGIN;\n")
            for r in rows:
                vals = ", ".join(_sql_lit(r.get(c)) for c in cols)
                f.write(
                    f"INSERT INTO oportunidades ({col_list}) VALUES ({vals}) "
                    f"ON CONFLICT (id_registro) DO UPDATE SET {upd_set};\n"
                )
            f.write("COMMIT;\n")
        print(f"Arquivo SQL gerado com {len(rows)} oportunidades: {out_path}")
        return 0

    if not args.via_rest:
        db_url = get_settings()["database_url"]
        if db_url:
            try:
                import psycopg
                placeholders = ", ".join(["%s"] * len(cols))
                sql = f"INSERT INTO oportunidades ({col_list}) VALUES ({placeholders}) ON CONFLICT (id_registro) DO UPDATE SET {upd_set}"
                with psycopg.connect(db_url, connect_timeout=4, prepare_threshold=None) as pg:
                    with pg.cursor() as cur:
                        cur.executemany(sql, [[r.get(c) for c in cols] for r in rows])
                    pg.commit()
                print(f"Sincronizadas {len(rows)} oportunidades para o PostgreSQL direto com sucesso.")
                return 0
            except Exception as exc:
                print(f"Postgres direto indisponível ({exc}); enviando via Supabase REST HTTPS...")

    sent = sync_rows_via_supabase_rest(rows)
    print(f"Sincronizadas {sent} oportunidades para o Supabase via HTTPS com sucesso.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
