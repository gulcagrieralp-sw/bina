"""Zamanlanmış işler. Demo için elle çalıştırılır:

    cd backend
    python -m app.core.jobs anonymize            # olay kapandıktan 90 gün sonra
    python -m app.core.jobs anonymize --days 0   # (deneme) hemen

Anonimleştirmede bildirimin subject_person_id ve reporter_device_id alanları boşaltılır;
durum ve zaman kalır (değişiklik notu 2, bölüm 3-4).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import clock
from app.models import tables as t

RETENTION_DAYS = 90


def anonymize(s: Session, now: datetime, days: int = RETENTION_DAYS) -> int:
    """Kapanışından bu yana 'days' gün geçmiş olayların bildirimlerini anonimleştirir.
    Hiçbir olaya bağlı olmayan bildirimler (normal günlerde 'güvendeyim') aynı süre sonra
    anonimleştirilir; aktif olaya bağlı bildirimlere dokunulmaz."""
    cutoff = now - timedelta(days=days)
    old_events = select(t.Event.id).where(t.Event.status == "closed", t.Event.closed_at <= cutoff)
    where = (t.Report.anonymized_at.is_(None)) & (
        t.Report.event_id.in_(old_events)
        | (t.Report.event_id.is_(None) & (t.Report.received_at <= cutoff))
    )
    res = s.execute(update(t.Report).where(where).values(
        subject_person_id=None, reporter_device_id=None, signature=None, anonymized_at=now))
    return res.rowcount or 0


def main(argv: list[str] | None = None) -> None:
    from .db import make_engine, session_factory, session_scope

    ap = argparse.ArgumentParser(prog="python -m app.core.jobs")
    sub = ap.add_subparsers(dest="job", required=True)
    a = sub.add_parser("anonymize", help="Eski bildirimleri anonimleştir")
    a.add_argument("--days", type=int, default=RETENTION_DAYS)
    args = ap.parse_args(argv)

    factory = session_factory(make_engine())
    with session_scope(factory) as s:
        if args.job == "anonymize":
            n = anonymize(s, clock.now(), args.days)
            print(f"{n} bildirim anonimleştirildi")


if __name__ == "__main__":
    main()
