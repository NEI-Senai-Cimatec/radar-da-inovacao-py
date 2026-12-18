"""Runner CLI de coleta completa ou filtrada (equivalente ao tools/auto_collect.R)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.collectors.events_collector import collect_all_eventos
from app.collectors.registry import collect_all_sources
from app.db import get_db, init_database


def main() -> int:
    parser = argparse.ArgumentParser(description="Coletor automático Radar da Inovação (Python)")
    parser.add_argument("--sources", help="IDs das fontes separados por vírgula", default="")
    parser.add_argument("--max-pages", type=int, default=5)
    parser.add_argument("--max-records", type=int, default=20)
    parser.add_argument("--use-ai", action="store_true")
    parser.add_argument("--reset-db", action="store_true")
    parser.add_argument("--eventos-only", action="store_true", help="Rastreia apenas eventos/congressos")
    args = parser.parse_args()

    db = init_database(get_db())
    if args.eventos_only:
        ev_res = collect_all_eventos(db)
        print(f"Eventos concluídos: {ev_res['saved']} salvos de {ev_res['total_found']} encontrados.")
        return 0

    src_list = [s.strip() for s in args.sources.split(",") if s.strip()] or None
    res = collect_all_sources(
        db,
        source_ids=src_list,
        max_pages=args.max_pages,
        max_records=args.max_records,
        use_ai=args.use_ai,
        reset_db=args.reset_db,
    )
    print(f"Coleta concluída: {res['total_saved']} registros processados em {res['total_sources']} fontes.")
    if src_list is None:
        ev_res = collect_all_eventos(db)
        print(f"Eventos concluídos: {ev_res['saved']} salvos de {ev_res['total_found']} encontrados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
