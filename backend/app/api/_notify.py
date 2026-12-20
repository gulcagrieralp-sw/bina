"""Durum değişince: binanın updated_at'i ilerler (/state?since= için) ve WebSocket ile
binadaki ekranlara rolüne göre yeni durum itilir."""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import BackgroundTasks, Request
from sqlalchemy.orm import Session

from app.core.deps import now

from app.services.common import touch


def changed(request: Request, tasks: BackgroundTasks, s: Session, building_ids: Iterable[str],
            reason: str) -> None:
    ids = sorted({b for b in building_ids if b})
    if not ids:
        return
    touch(s, ids, now())
    s.commit()
    tasks.add_task(request.app.state.hub.broadcast_many, ids, {"reason": reason})
