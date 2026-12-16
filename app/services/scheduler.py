"""Agendador recorrente de coleta automática (Segundas-feiras 00:00 BRT)."""
from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from app.config import STATUS_TZ_NAME, get_settings

TZ = ZoneInfo(STATUS_TZ_NAME)


def is_collection_due(last_run: datetime | None, now: datetime | None = None, target_weekday: int = 0, target_hour: int = 0) -> bool:
    nw = now.astimezone(TZ) if now else datetime.now(TZ)
    days_since_target = (nw.weekday() - target_weekday) % 7
    scheduled = (nw - timedelta(days=days_since_target)).replace(hour=target_hour, minute=0, second=0, microsecond=0)
    if nw < scheduled:
        scheduled -= timedelta(days=7)
    if last_run is None:
        return True
    lr = last_run.astimezone(TZ) if last_run.tzinfo else last_run.replace(tzinfo=TZ)
    return lr < scheduled


class AutoCollectionScheduler:
    def __init__(self, db_getter: Callable, collect_runner: Callable) -> None:
        self.db_getter = db_getter
        self.collect_runner = collect_runner
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running_collection = False
        self._lock = threading.Lock()

    def _get_last_success_time(self) -> datetime | None:
        try:
            db = self.db_getter()
            rows = db.query("SELECT MAX(data_execucao) AS ts FROM logs_coleta WHERE status_execucao IN ('sucesso', 'parcial')")
            ts = rows[0]["ts"] if rows else None
            if not ts:
                return None
            return datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
        except Exception:
            return None

    def _tick(self) -> None:
        with self._lock:
            if self._running_collection:
                return
            last_t = self._get_last_success_time()
            wd = int(os.getenv("AUTO_SCHEDULER_WEEKDAY", "0") or 0)
            hr = int(os.getenv("AUTO_SCHEDULER_HOUR", "0") or 0)
            if not is_collection_due(last_t, target_weekday=wd, target_hour=hr):
                return
            self._running_collection = True

        def _worker() -> None:
            try:
                self.collect_runner()
            finally:
                with self._lock:
                    self._running_collection = False

        threading.Thread(target=_worker, name="auto_collect_job", daemon=True).start()

    def start(self) -> None:
        if not get_settings()["auto_scheduler_enabled"] or (self._thread and self._thread.is_alive()):
            return

        def _loop() -> None:
            while not self._stop_event.wait(timeout=120.0):
                self._tick()

        self._thread = threading.Thread(target=_loop, name="radar_auto_scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
