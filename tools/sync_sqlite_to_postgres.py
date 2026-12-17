"""Sincroniza a base local SQLite (funding_intelligence.sqlite) para PostgreSQL / Supabase.

Uso:
  1) Direto via DATABASE_URL (em rede sem bloqueio nas portas 6543/5432):
     python tools/sync_sqlite_to_postgres.py

  2) Gerando arquivo SQL para colar/importar no Supabase SQL Editor (via HTTPS):
     python tools/sync_sqlite_to_postgres.py --sql-out supabase_sync.sql
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings


def _sql_lit(val: object) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val).replace("'", "''")
    return f"'{s}'"


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincroniza oportunidades do SQLite local para o Supabase/PostgreSQL.")
    parser.add_argument("--sqlite", default=str(ROOT / "funding_intelligence.sqlite"), help="Caminho do SQLite local")
    parser.add_argument("--sql-out", default="", help="Se informado, gera arquivo .sql em vez de conectar direto no Postgres")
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

    db_url = get_settings()["database_url"]
    if not db_url:
        print("ERRO: DATABASE_URL não configurado no .env.")
        return 1

    import psycopg
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"INSERT INTO oportunidades ({col_list}) VALUES ({placeholders}) ON CONFLICT (id_registro) DO UPDATE SET {upd_set}"
    with psycopg.connect(db_url, connect_timeout=10, prepare_threshold=None) as pg:
        with pg.cursor() as cur:
            cur.executemany(sql, [[r.get(c) for c in cols] for r in rows])
        pg.commit()
    print(f"Sincronizadas {len(rows)} oportunidades para o PostgreSQL com sucesso.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
