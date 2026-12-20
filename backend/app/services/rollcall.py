"""Olay (yoklama) tetikleme (A), POST /reports ile bildirim alma (B'nin girdisi) ve kaynak
uyarıları (E). Olay 'active' iken oda ve kişi ayrıntısı komşulara açılır; kapatılınca kapanır.

Rol istemciden alınmaz; sunucu cihazın kayıtlı olduğu dairelere bakarak belirler:
  ekip hesabı → team; kişinin kendisi → self; aynı daire → household;
  aynı bina → neighbor; diğer herkes → outside.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterable
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from algorithm.engine import trigger as A
from algorithm.engine.dispatch import Alert as DAlert
from algorithm.engine.dispatch import Helper, Target, plan_alerts
from algorithm.models.domain import Status
from algorithm.engine.external import ExternalReport as ExtReport
from algorithm.engine.geo import haversine_m
from algorithm.engine.merge import merge
from algorithm.engine.priority import BUCKET_AWAITING
from app.core import clock
from app.models import tables as t
from app.core.domain_map import compute, people_and_reports, snapshot
from app.schemas.requests import ReportIn, SyncIn
from app.core.security import report_message, verify_signature

from .common import active_event, audit, last_event, person_building_ids, person_unit_ids, touch

DISPATCH_RADIUS_M = 200
ALLOWED_FUTURE_SKEW_MIN = 10   # telefon saati sunucudan bu kadar ileri olabilir


# --- Tetikleme ---------------------------------------------------------------------

def start_event(s: Session, b: t.Building, kind: str, now: datetime, drill: bool = False,
                actor: str = "system") -> t.Event:
    ev = t.Event(id=f"ev-{secrets.token_hex(5)}", building_id=b.id, trigger_kind=kind,
                 is_drill=drill, status="active", started_at=now)
    s.add(ev)
    audit(s, actor, "event_started", now, b.id, {"kind": kind, "drill": drill})
    touch(s, [b.id], now)
    s.flush()
    run_dispatch(s, b, now)
    return ev


def close(ev: t.Event, now: datetime) -> None:
    ev.status = "closed"
    ev.closed_at = now


def manual_event(s: Session, b: t.Building, account: t.Account, drill: bool, now: datetime) -> t.Event:
    last = last_event(s, b.id)
    decision = A.evaluate(b.lat, b.lng, now, manual=True,
                          last_rollcall_start=last.started_at if last else None)
    if not decision.start:
        raise HTTPException(409, decision.reason or "Yoklama başlatılamadı")
    if last and last.status == "active":
        close(last, now)
    return start_event(s, b, "manual", now, drill, f"account:{account.id}")


def close_event(s: Session, b: t.Building, account: t.Account, now: datetime) -> t.Event:
    ev = active_event(s, b.id)
    if ev is None:
        raise HTTPException(409, "Açık olay yok")
    close(ev, now)
    audit(s, f"account:{account.id}", "event_closed", now, b.id)
    touch(s, [b.id], now)
    return ev


def evaluate_auto(s: Session, b: t.Building, now: datetime,
                  quakes: list[A.QuakeNotice] = ()) -> t.Event | None:
    """Otomatik tetikleyicileri değerlendirir: sarsıntı, doğrulanmış hasar ve (yalnızca geldiği
    anda verilirse) resmi deprem bildirimi. Eski bir deprem bildirimi sonradan gelen her
    istekte yeniden tetiklemez; resmi bildirim geldiği an tüm binalar için bir kez bakılır."""
    last = last_event(s, b.id)
    if last and last.status == "active":
        return None
    shakes = [A.ShakeSignal(x.device_id, x.ts) for x in s.scalars(
        select(t.ShakeSignal).where(t.ShakeSignal.building_id == b.id,
                                    t.ShakeSignal.ts > now - timedelta(minutes=2)))]
    damage = [ExtReport(e.id, e.device_id, e.kind, e.ts, e.lat, e.lng, e.building_id, e.source)
              for e in s.scalars(select(t.ExternalReport).where(
                  t.ExternalReport.building_id == b.id,
                  t.ExternalReport.ts > now - timedelta(hours=1)))]
    decision = A.evaluate(b.lat, b.lng, now, list(quakes), shakes, damage,
                          last_rollcall_start=last.started_at if last else None)
    if decision.start:
        return start_event(s, b, decision.kind, now)
    return None


# --- POST /reports -------------------------------------------------------------------------

def derive_role(s: Session, device: t.Device, subject_id: str) -> str:
    if device.account_id:
        acc = s.get(t.Account, device.account_id)
        if acc and acc.role == "team":
            return "team"
    me = device.person_id
    if me is None:
        return "outside"
    if me == subject_id:
        return "self"
    if set(person_unit_ids(s, me)) & set(person_unit_ids(s, subject_id)):
        return "household"
    if person_building_ids(s, me) & person_building_ids(s, subject_id):
        return "neighbor"
    return "outside"


def _latest_self_status(s: Session, device: t.Device, before: datetime, batch: list[t.Report]) -> str | None:
    """Hane üyesinin kendi beyanı (telefonsuz kişi kuralı için sunucu doğrular)."""
    candidates = [r for r in batch if r.reporter_role == "self" and r.ts <= before]
    db_row = s.scalar(select(t.Report).where(
        t.Report.reporter_device_id == device.id, t.Report.reporter_role == "self",
        t.Report.subject_person_id == device.person_id, t.Report.ts <= before,
    ).order_by(t.Report.ts.desc(), t.Report.id.desc()))
    if db_row:
        candidates.append(db_row)
    if not candidates:
        return None
    return max(candidates, key=lambda r: (r.ts, r.id)).status


def sync(s: Session, device: t.Device, data: SyncIn, now: datetime) -> dict:
    """Kuyruktaki bildirimler. Daha önce görülen id'ler yok sayılır (duplicate)."""
    accepted, duplicates, rejected = [], [], []
    results: list[dict] = []
    affected: set[str] = set()
    jwk = json.loads(device.public_key) if device.public_key else None
    batch: list[t.Report] = []

    # Kişinin kendi kaydı önce: aynı paketteki "Yanımda" kayıtları onun durumuna bakar
    seen: set[str] = set()
    for r in sorted(data.reports, key=lambda x: (clock.as_utc(x.ts),
                                                 x.subject_person_id != device.person_id, x.id)):
        reason = "duplicate" if r.id in seen else _check(s, r, jwk, now)
        seen.add(r.id)
        if reason == "duplicate":
            duplicates.append(r.id)
            results.append({"id": r.id, "result": "duplicate"})
            continue
        if reason:
            rejected.append({"id": r.id, "reason": reason})
            results.append({"id": r.id, "result": "rejected", "reason": reason})
            continue
        ts = clock.as_utc(r.ts)
        role = derive_role(s, device, r.subject_person_id)
        self_status = r.reporter_self_status
        if role == "household":
            self_status = _latest_self_status(s, device, ts, batch)
        if role == "self":
            self_status = r.status
        buildings = person_building_ids(s, r.subject_person_id)
        ev = next((e for e in (active_event(s, b) for b in sorted(buildings)) if e), None)
        row = t.Report(id=r.id, event_id=ev.id if ev else None, subject_person_id=r.subject_person_id,
                       reporter_device_id=device.id, reporter_role=role, status=r.status,
                       reporter_self_status=self_status, ts=ts, signature=r.signature, received_at=now)
        s.add(row)
        batch.append(row)
        accepted.append(r.id)
        results.append({"id": r.id, "result": "accepted"})
        affected |= buildings
    s.flush()

    started: list[str] = []
    if data.shakes and device.person_id:
        for bid in person_building_ids(s, device.person_id):
            for sh in data.shakes:
                s.add(t.ShakeSignal(device_id=device.id, building_id=bid,
                                    ts=clock.as_utc(sh.ts)))
            s.flush()
            if evaluate_auto(s, s.get(t.Building, bid), now):
                started.append(bid)
                affected.add(bid)

    for bid in affected:
        run_dispatch(s, s.get(t.Building, bid), now)
    touch(s, affected, now)
    return {"results": results, "accepted": accepted, "duplicates": duplicates, "rejected": rejected,
            "events_started": started, "affected_buildings": sorted(affected)}


def _check(s: Session, r: ReportIn, jwk: dict | None, now: datetime) -> str | None:
    if s.get(t.Report, r.id) is not None:
        return "duplicate"
    if s.get(t.Person, r.subject_person_id) is None:
        return "Kişi bulunamadı"
    ts = clock.as_utc(r.ts)
    if ts > now + timedelta(minutes=ALLOWED_FUTURE_SKEW_MIN):
        return "Bildirim zamanı ileri bir tarih olamaz"
    if jwk is None:
        return "Cihaz anahtarı yok"
    msg = report_message(r.id, r.subject_person_id, r.status, r.reporter_self_status, ts)
    if not verify_signature(jwk, msg, r.signature):
        return "İmza doğrulanamadı"
    return None


# --- E. Kaynak uyarıları -----------------------------------------------------------

def _to_alert(a: t.Alert) -> DAlert:
    return DAlert(a.id, a.unit_id, a.resource, a.person_id, a.sent_at, a.response)


def run_dispatch(s: Session, b: t.Building, now: datetime) -> list[t.Alert]:
    """Aktif olayda (tatbikat dahil) öncelik listesine göre uyarı üretir."""
    ev = active_event(s, b.id)
    if ev is None:
        return []
    state = compute(snapshot(s, b.id, now), now)
    targets = [Target(i.household_id, b.id, b.lat, b.lng)
               for i in state.priority if i.bucket != BUCKET_AWAITING]
    if not targets:
        return []

    near = [x for x in s.scalars(select(t.Building))
            if x.id == b.id or haversine_m(x.lat, x.lng, b.lat, b.lng) <= DISPATCH_RADIUS_M]
    holders = s.execute(
        select(t.Resource.person_id, t.Resource.kind, t.Unit.building_id)
        .join(t.PersonUnit, t.PersonUnit.person_id == t.Resource.person_id)
        .join(t.Unit, t.Unit.id == t.PersonUnit.unit_id)
        .where(t.Unit.building_id.in_([x.id for x in near]))
    ).all()
    if not holders:
        return []
    pos = {x.id: (x.lat, x.lng) for x in near}
    res: dict[tuple[str, str], set[str]] = {}
    for pid, kind, bid in holders:
        res.setdefault((pid, bid), set()).add(kind)
    people, reports = people_and_reports(s, sorted({pid for pid, _, _ in holders}))
    states = merge(reports, people)
    helpers = [Helper(pid, bid, *pos[bid], frozenset(kinds), states[pid].status)
               for (pid, bid), kinds in res.items() if pid in states]

    # Yalnızca aktif olaylardaki uyarılar: kapanan olaydaki kabul kişiyi meşgul tutmaz
    existing = list(s.scalars(
        select(t.Alert).join(t.Event, t.Event.id == t.Alert.event_id)
        .where(t.Event.status == "active",
               t.Alert.person_id.in_([h.person_id for h in helpers]) | (t.Alert.event_id == ev.id))))
    damage = {b.id: b.damage_status}
    new = plan_alerts(targets, damage, helpers, [_to_alert(a) for a in existing], now,
                      lambda: f"al-{secrets.token_hex(5)}")
    rows = []
    for a in new:
        row = t.Alert(id=a.id, event_id=ev.id, unit_id=a.household_id, resource=a.resource,
                      person_id=a.person_id, sent_at=now)
        s.add(row)
        rows.append(row)
    s.flush()
    return rows


def respond_alert(s: Session, alert: t.Alert, person_id: str, accept: bool, now: datetime) -> t.Alert:
    from algorithm.engine.config import ALERT_TIMEOUT_SEC

    if alert.person_id != person_id:
        raise HTTPException(403, "Bu uyarı size gönderilmedi")
    if alert.response is not None:
        raise HTTPException(409, "Bu uyarıya zaten yanıt verdiniz")
    if now - alert.sent_at >= timedelta(seconds=ALERT_TIMEOUT_SEC):
        raise HTTPException(409, "Süre doldu; uyarı sıradaki kişiye geçti")
    alert.response = "accepted" if accept else "declined"
    alert.responded_at = now
    s.flush()
    unit = s.get(t.Unit, alert.unit_id)
    run_dispatch(s, unit.building, now)
    return alert


def buildings_of_alerts(s: Session, alerts: Iterable[t.Alert]) -> set[str]:
    return {s.get(t.Unit, a.unit_id).building_id for a in alerts}


def statuses_allowed() -> set[str]:
    return {Status.SAFE.value, Status.NEEDS_HELP.value, Status.OUTSIDE.value}
