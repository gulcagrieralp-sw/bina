"""Veritabanı kayıtlarını algoritma paketinin tiplerine çevirir.

Algoritma veritabanını bilmez; bu katman tek yönlü köprüdür. Zamanlar veritabanında UTC'dir;
saate bağlı hesaplar (gece başlangıç olasılığı, takvim günü, '04:21' gösterimi) için 'şimdi'
ve bildirim zamanları Türkiye saatine çevrilir. Saat dilimli zamanların karşılaştırması
dilimden bağımsız olduğu için diğer zamanlar olduğu gibi kalır.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from algorithm.models import domain as d
from algorithm.engine.config import SIGNAL_WINDOW_MIN
from algorithm.engine.external import ExternalReport as ExtReport
from algorithm.engine.external import life_signs
from algorithm.engine.merge import merge
from algorithm.engine.presence import Guest, Placement, Registration, presence
from algorithm.engine.priority import PriorityItem, priority_list

from app.models import tables as t
from .clock import local


@dataclass
class BuildingSnapshot:
    building: t.Building
    households: list[d.Household]
    people: dict[str, d.Person]
    registrations: dict[str, list[Registration]]
    placements: dict[str, Placement]
    signals: dict[str, dict[str, list[str]]]          # kişi → bina → sinyaller
    guests: list[Guest]
    reports: list[d.Report]
    external: list[ExtReport]
    units: dict[str, t.Unit] = field(default_factory=dict)


def needs_of(s: Session, person_ids: list[str]) -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = defaultdict(list)
    for pid, need in s.execute(select(t.PersonNeed.person_id, t.PersonNeed.need)
                               .where(t.PersonNeed.person_id.in_(person_ids))):
        out[pid].append(need)
    return {pid: tuple(sorted(v)) for pid, v in out.items()}


def _person(p: t.Person, household_ids: list[str], needs: tuple[str, ...]) -> d.Person:
    return d.Person(id=p.id, household_ids=tuple(sorted(household_ids)), has_phone=p.has_phone,
                    age_group=p.age_group, special=needs)


def _weekdays(text: str | None) -> frozenset[int] | None:
    if text is None:
        return None
    return frozenset(int(x) for x in text.split(",") if x.strip() != "")


def snapshot(s: Session, building_id: str, now: datetime) -> BuildingSnapshot:
    building = s.get(t.Building, building_id)
    if building is None:
        raise KeyError(building_id)
    units = {u.id: u for u in building.units}

    members = s.execute(
        select(t.PersonUnit.person_id, t.PersonUnit.unit_id).where(t.PersonUnit.unit_id.in_(units))
    ).all()
    person_ids = sorted({pid for pid, _ in members})
    by_unit: dict[str, list[str]] = defaultdict(list)
    for pid, uid in members:
        by_unit[uid].append(pid)

    all_regs = s.execute(
        select(t.PersonUnit, t.Unit.building_id)
        .join(t.Unit, t.Unit.id == t.PersonUnit.unit_id)
        .where(t.PersonUnit.person_id.in_(person_ids))
    ).all()
    registrations: dict[str, list[Registration]] = defaultdict(list)
    hh_of: dict[str, list[str]] = defaultdict(list)
    unit_building: dict[str, str] = {}
    for pu, bid in all_regs:
        registrations[pu.person_id].append(
            Registration(bid, pu.unit_id, pu.label or "", _weekdays(pu.calendar_weekdays)))
        hh_of[pu.person_id].append(pu.unit_id)
        unit_building[pu.unit_id] = bid

    rows = s.scalars(select(t.Person).where(t.Person.id.in_(person_ids))).all()
    needs = needs_of(s, person_ids)
    people = {p.id: _person(p, hh_of[p.id], needs.get(p.id, ())) for p in rows}
    placements = {
        p.id: Placement(
            mode=p.active_mode,
            building_id=unit_building.get(p.active_unit_id) if p.active_unit_id else None,
            selected_at=p.active_selected_at,
            until=p.active_until,
        )
        for p in rows
    }

    signals: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    oldest = now - timedelta(minutes=max(SIGNAL_WINDOW_MIN.values()))
    for sig in s.scalars(select(t.Signal).where(t.Signal.person_id.in_(person_ids), t.Signal.ts >= oldest)):
        window = SIGNAL_WINDOW_MIN.get(sig.kind)
        if window is not None and timedelta(0) <= now - sig.ts <= timedelta(minutes=window):
            signals[sig.person_id][sig.building_id].append(sig.kind)

    guests = [
        Guest(g.unit_id, g.count, g.until, g.guest_person_id)
        for g in s.scalars(select(t.Guest).where(t.Guest.unit_id.in_(units)))
    ]

    reports = _reports(s, person_ids)

    external = [
        ExtReport(e.id, e.device_id or "", e.kind, e.ts, e.lat, e.lng, e.building_id, e.source,
                  e.floor, e.facade, e.count)
        for e in s.scalars(select(t.ExternalReport).where(t.ExternalReport.building_id == building_id))
    ]

    households = [
        d.Household(u.id, building_id, u.floor, u.facade, unit_title(u), sorted(by_unit.get(u.id, [])))
        for u in building.units
    ]
    return BuildingSnapshot(building, households, people, dict(registrations), placements,
                            signals, guests, reports, external, units)


def unit_title(u: t.Unit) -> str:
    names = {"north": "kuzey", "south": "güney", "east": "doğu", "west": "batı"}
    return f"{u.floor}. kat {names.get(u.facade, u.facade)}"


def people_and_reports(s: Session, person_ids: list[str]) -> tuple[dict[str, d.Person], list[d.Report]]:
    """Bina dışından kişiler (ör. 200 m içindeki kaynak sahipleri) için durum hesabı girdisi."""
    regs = s.execute(select(t.PersonUnit.person_id, t.PersonUnit.unit_id)
                     .where(t.PersonUnit.person_id.in_(person_ids))).all()
    hh: dict[str, list[str]] = defaultdict(list)
    for pid, uid in regs:
        hh[pid].append(uid)
    rows = s.scalars(select(t.Person).where(t.Person.id.in_(person_ids))).all()
    needs = needs_of(s, person_ids)
    return ({p.id: _person(p, hh[p.id], needs.get(p.id, ())) for p in rows},
            _reports(s, person_ids))


def _reports(s: Session, person_ids: list[str]) -> list[d.Report]:
    rows = s.execute(
        select(t.Report, t.Person.display_name, t.Device.person_id)
        .outerjoin(t.Device, t.Device.id == t.Report.reporter_device_id)
        .outerjoin(t.Person, t.Person.id == t.Device.person_id)
        .where(t.Report.subject_person_id.in_(person_ids))
    ).all()
    reporter_ids = {rep for _, _, rep in rows if rep}
    reporter_units = dict(s.execute(
        select(t.Person.id, t.Unit.label).join(t.Unit, t.Unit.id == t.Person.active_unit_id)
        .where(t.Person.id.in_(reporter_ids))
    ).all()) if reporter_ids else {}
    return [
        d.Report(
            id=r.id, subject_person_id=r.subject_person_id, reporter_device_id=r.reporter_device_id or "",
            reporter_role=d.Role(r.reporter_role), status=d.Status(r.status), ts=local(r.ts),
            reporter_self_status=d.Status(r.reporter_self_status) if r.reporter_self_status else None,
            reporter_name=name, reporter_unit=reporter_units.get(rep_pid) if rep_pid else None,
            reporter_person_id=rep_pid,
        )
        for r, name, rep_pid in rows
    ]


@dataclass
class BuildingState:
    states: dict[str, d.PersonState]
    presence_here: dict[str, float]
    priority: list[PriorityItem]


def compute(snap: BuildingSnapshot, now: datetime, signs=None) -> BuildingState:
    """B → C → D zinciri: kişi durumları, bu binada olma olasılıkları, öncelik listesi.
    'Ses duyuldu' bildirimleri (G) verilmezse binanın dış bildirimlerinden çıkarılır."""
    if signs is None:
        signs = life_signs(snap.external, snap.households)
    now_tr = local(now)        # gece/gündüz ve takvim günü Türkiye saatine göre
    states = merge(snap.reports, snap.people)
    bid = snap.building.id
    here = {
        pid: presence(snap.registrations.get(pid, []), snap.placements.get(pid, Placement()),
                      snap.signals.get(pid, {}), now_tr, states[pid].status).get(bid, 0.0)
        for pid in snap.people
    }
    items = priority_list(snap.households, snap.people, states, here, now_tr, signs, snap.guests)
    return BuildingState(states, here, items)
