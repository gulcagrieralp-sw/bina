"""G. Dış bildirimler: komşu notu, yoldan geçenin bildirimi, kayıtsız bina olayı.

Bildirimin kaynağı sunucuda belirlenir: ekip hesabı → team; binada kayıtlı → resident;
diğer herkes → outside. Konum ve zaman kuralları (G-1, G-2) ekip dışındaki herkese uygulanır.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from algorithm.engine import external as G
from app.models import tables as t
from app.schemas.requests import ExternalIn

from .common import active_event, person_building_ids, touch
from .rollcall import evaluate_auto, run_dispatch
from .views import _ext


def _last_quake(s: Session, now: datetime) -> datetime | None:
    return s.scalar(select(t.QuakeNotice.ts).where(t.QuakeNotice.ts <= now)
                    .order_by(t.QuakeNotice.ts.desc()))


def _source(s: Session, device: t.Device, account: t.Account | None, building_id: str | None) -> str:
    if account is not None and account.role == "team":
        return "team"
    if building_id and device.person_id and building_id in person_building_ids(s, device.person_id):
        return "resident"
    return "outside"


def submit(s: Session, device: t.Device, account: t.Account | None, building: t.Building | None,
           data: ExternalIn, now: datetime) -> dict:
    existing = s.get(t.ExternalReport, data.id)
    if existing is not None:
        return {"id": data.id, "duplicate": True}
    bid = building.id if building else None
    source = _source(s, device, account, bid)
    report = G.ExternalReport(data.id, device.id, data.kind, now, data.lat, data.lng, bid, source,
                              data.floor, data.facade, data.count)
    if source != "team":
        rc_active = building is not None and active_event(s, building.id) is not None
        v = G.validate(report, building.lat if building else None, building.lng if building else None,
                       now, rc_active, _last_quake(s, now))
        if not v.ok:
            raise HTTPException(422, v.reason)
    if building is None and data.kind not in G.DAMAGE_KINDS + (G.SOUND_HEARD, G.PERSON_RESCUED):
        raise HTTPException(422, "Kayıtsız bina için yalnızca hasar, ses ya da kişi çıkarıldı bildirilebilir")

    s.add(t.ExternalReport(id=data.id, device_id=device.id, building_id=bid, kind=data.kind,
                           source=source, floor=data.floor, facade=data.facade, count=data.count,
                           text=data.text, lat=data.lat, lng=data.lng, ts=now, received_at=now))
    s.flush()

    group_q = select(t.ExternalReport).where(
        t.ExternalReport.building_id == bid if bid else t.ExternalReport.building_id.is_(None))
    group = [_ext(r) for r in s.scalars(group_q)]
    flagged = data.id in G.flagged_ids(group)
    same_kind = [r for r in group if r.kind == data.kind and r.id not in G.flagged_ids(group)]
    verified = (not flagged) and G.is_verified(report, same_kind)

    started = False
    if building is not None:
        damage = G.verified_damage(group)
        if damage != building.damage_status:
            building.damage_status = damage
        if evaluate_auto(s, building, now):
            started = True
        run_dispatch(s, building, now)
        touch(s, [building.id], now)
    return {"id": data.id, "source": source, "verified": verified, "flagged": flagged,
            "event_started": started}
