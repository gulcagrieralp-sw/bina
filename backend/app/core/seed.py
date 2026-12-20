"""seed.json'ı veritabanına yükler. /demo/reset bunu çağırır; her prova aynı başlangıçtan
başlar. Tüm zamanlar meta.demo_time'a (Türkiye saati) göre göreli yazılmıştır; veritabanına
UTC olarak yazılır. Veri tamamen sentetiktir: gerçek kişi, adres ya da telefon yoktur."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import tables as t
from .clock import as_utc
from .codes import address_key
from .db import ROOT
from .templates import template_rooms

SEED_PATH = ROOT / "data" / "seed.json"
DRAFT_LIFETIME_DAYS = 7


def read_seed(path: Path = SEED_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def demo_time(seed: dict) -> datetime:
    """Demo anı, UTC (seed'de Türkiye saatiyle yazılıdır)."""
    return as_utc(datetime.fromisoformat(seed["meta"]["demo_time"]))


def load_seed(session: Session, seed: dict | None = None) -> datetime:
    """Seed'i boş veritabanına yazar, demo anını (UTC) döner."""
    seed = seed or read_seed()
    now = demo_time(seed)
    created = now - timedelta(days=30)

    for a in seed["accounts"]:
        session.add(t.Account(id=a["id"], email=a["email"], role=a["role"], org=a.get("org"),
                              created_at=created))
    for q in seed.get("quake_notices", []):
        session.add(t.QuakeNotice(id=q["id"], magnitude=q["magnitude"], lat=q["lat"], lng=q["lng"],
                                  ts=now - timedelta(minutes=q["minutes_before"])))
    session.flush()

    for b in seed["buildings"]:
        _load_building(session, b, now, created)
    session.flush()

    for r in seed.get("extra_registrations", []):
        pu = session.get(t.PersonUnit, (r["person"], r["unit"]))
        if pu is None:
            pu = t.PersonUnit(person_id=r["person"], unit_id=r["unit"], joined_at=created)
            session.add(pu)
        pu.label = r.get("label")
        cal = r.get("calendar_weekdays")
        pu.calendar_weekdays = ",".join(str(d) for d in cal) if cal is not None else None

    for p in seed.get("placements", []):
        person = session.get(t.Person, p["person"])
        person.active_mode = p["mode"]
        person.active_unit_id = p.get("unit")
        person.active_selected_at = now - timedelta(days=p.get("selected_days_before", 0))
        if "until_hours" in p:
            person.active_until = now + timedelta(hours=p["until_hours"])

    for s in seed.get("signals", []):
        session.add(t.Signal(person_id=s["person"], building_id=s["building"], kind=s["kind"],
                             ts=now - timedelta(minutes=s["minutes_before"])))
    for i, g in enumerate(seed.get("guests", [])):
        session.add(t.Guest(id=f"g{i}", unit_id=g["unit"], count=g["count"],
                            until=now + timedelta(hours=g["until_hours"])))
    session.flush()
    return now


def _load_building(session: Session, b: dict, now: datetime, created: datetime) -> None:
    addr = b["address"]
    status = b["status"]
    if status == "draft":
        b_created = now - timedelta(days=DRAFT_LIFETIME_DAYS - b.get("expires_in_days", DRAFT_LIFETIME_DAYS))
        expires = b_created + timedelta(days=DRAFT_LIFETIME_DAYS)
    else:
        b_created, expires = created, None
    building = t.Building(
        id=b["id"], name=b["name"], province=addr["province"], district=addr["district"],
        neighborhood=addr["neighborhood"], street=addr["street"], door_no=addr["door_no"],
        address_key=address_key(addr["province"], addr["district"], addr["neighborhood"],
                                addr["street"], addr["door_no"]),
        lat=b["lat"], lng=b["lng"], floors=b["floors"], status=status, admin_account_id=b["admin"],
        synthetic=True, created_at=b_created, expires_at=expires,
        verified_at=b_created if status == "verified" else None, updated_at=created,
    )
    session.add(building)
    session.flush()

    positions: dict[int, int] = {}
    for u in b["units"]:
        pos = positions[u["floor"]] = positions.get(u["floor"], 0) + 1
        unit_id = f"{b['id']}-{u['label']}"
        unit = t.Unit(
            id=unit_id, building_id=b["id"], label=u["label"], floor=u["floor"], position=pos,
            facade=u["facade"], street_side="street" if u["facade"] == "north" else "back",
            unit_type=u["type"], invite_code=u["code"],
        )
        session.add(unit)
        session.flush()

        bedrooms: list[t.Room] = []
        sides = u.get("bedroom_sides", [])
        for i, (name, kind) in enumerate(template_rooms(u["type"])):
            side = None
            if kind == "bedroom":
                side = sides[len(bedrooms)] if len(bedrooms) < len(sides) else None
            room = t.Room(id=f"{unit_id}-r{i + 1}", unit_id=unit_id, name=name, kind=kind,
                          side=side, position=i)
            session.add(room)
            if kind == "bedroom":
                bedrooms.append(room)
        session.flush()

        responsible = None
        for n, p in enumerate(u["persons"], start=1):
            pid = p.get("id", f"{unit_id}-{n}")
            has_phone = p.get("phone", True)
            room_idx = p.get("room")
            needs = p.get("needs", [])
            health = any(x in t.HEALTH_NEEDS for x in needs)
            person = t.Person(
                id=pid, age_group=p["age"], display_name=p.get("nick"), has_phone=has_phone,
                health_consent_at=created if health else None,   # sentetik onay
                night_room_id=bedrooms[room_idx - 1].id if room_idx else None,
                active_mode="building", active_unit_id=unit_id, created_at=created,
            )
            session.add(person)
            session.flush()
            session.add(t.PersonUnit(person_id=pid, unit_id=unit_id, joined_at=created))
            for need in needs:
                session.add(t.PersonNeed(person_id=pid, need=need))
            for kind in p.get("resources", []):
                session.add(t.Resource(person_id=pid, kind=kind))
            if has_phone:
                session.add(t.Device(id=f"dev-{pid}", person_id=pid, created_at=created))
                responsible = responsible or pid
        if u["persons"]:
            unit.responsible_person_id = responsible
            unit.plan_completed_at = created
            unit.last_confirmed_at = created
            unit.next_check_at = created + timedelta(days=t.CHECK_INTERVAL_DAYS)
