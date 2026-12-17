"""Radar da Inovação - Pacote principal Python/FastAPI."""
from __future__ import annotations

__version__ = "12.0.0-py"
__all__ = ["app", "create_app", "__version__"]


def __getattr__(name: str):
    if name in {"app", "create_app"}:
        from app import main as _main

        return getattr(_main, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
