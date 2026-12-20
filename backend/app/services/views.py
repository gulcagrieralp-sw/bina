"""Rol bazlı bina görünümü (/state ve WebSocket), itfaiyeye devir özeti, yakınımdaki binalar
ve şehir haritası. Ayrım sunucuda yapılır; istemci filtrelemesine güvenilmez
(değişiklik notu 2, bölüm 4).

Kim ne görür:
  aynı hane         — kendi hanesinin isimleri, odaları, özel durumları (her zaman).
  aynı binadan komşu — aktif olay varken diğer hanelerin kat, daire, oda, yaş grupları ve özel
                      durumları; isim yok. Olay yokken diğer haneler için yalnızca kayıt durumu.
  yönetici          — yalnızca kayıt durumu; hiçbir zaman oda, kişi ya da durum yok.
  yakındaki yardımcı — aktif olayda, 150 m içinde, bina ayarı açıksa: komşu ile aynı (isim yok).
  ekip              — yalnızca aktif olay varken; isim yok; her erişim access_log'a yazılır.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from algorithm.engine.city_map import BuildingInput, city_ranking
from algorithm.engine.config import EXTERNAL_MAX_DISTANCE_M, STATUS_SEVERITY
from algorithm.models.domain import Status
from algorithm.engine.external import (
    DAMAGE_LABEL_TR,
    ExternalReport as ExtReport,
    flagged_ids,
    life_signs,
    unregistered_events,
)
from algorithm.engine.geo import haversine_m
from algorithm.engine.merge import source_label
from algorithm.engine.priority import BUCKET_AWAITING
from app.models import tables as t
from app.core.clock import local
from app.core.domain_map import BuildingSnapshot, compute, needs_of, snapshot

from .common import (
    AGE_TR,
    NEED_TR,
    SIDE_TR,
    access_log,
    active_event,
    age_summary,
    any_active_event,
    audit,
    auto_labels,
    unit_member_ids,
    unit_title,
)

NEARBY_LIST_RADIUS_M = 300
SAFETY_TEXT = ("Hasarlı binaya girmeyin. Enkaz üzerinde yürümeyin; sesle ve vurarak iletişim "
               "kurun. Ekip gelince bu ekranı gösterin.")
STATUS_TR = {"safe": "Güvende", "probably_safe": "Muhtemelen güvende", "no_news": "Haber yok",
             "outside": "Dışarıda", "needs_help": "Yardım lazım", "unregistered": "Kayıtsız"}
NO_ACCESS = "Bu binanın ayrıntılarını görme yetkiniz yok"
TEAM_NEEDS_EVENT = "Ekip paneli yalnızca aktif bir olay varken açılır"


@dataclass(frozen=True)
class Viewer:
    role: str                       # resident | team | admin | nearby
    person_id: str | None = None
    device_id: str | None = None
    account_id: str | None = None


def viewer_for(s: Session, b: t.Building, device: t.Device | None, account: t.Account | None,
               lat: float | None, lng: float | None) -> Viewer:
    """Soranın bu binaya göre rolü. Hiçbiri tutmazsa 403."""
    dev_id = device.id if device else None
    if account is not None and account.role == "team":
        if active_event(s, b.id) is None:
            raise HTTPException(403, TEAM_NEEDS_EVENT)
        return Viewer("team", device_id=dev_id, account_id=account.id)
    if device is not None and device.person_id:
        resident = s.scalar(select(t.PersonUnit.unit_id).join(t.Unit, t.Unit.id == t.PersonUnit.unit_id)
                            .where(t.PersonUnit.person_id == device.person_id, t.Unit.building_id == b.id))
        if resident:
            return Viewer("resident", device.person_id, dev_id)
    if account is not None and account.role == "admin" and b.admin_account_id == account.id:
        return Viewer("admin", device_id=dev_id, account_id=account.id)
    if (device is not None and lat is not None and lng is not None and b.nearby_helpers_visible
            and active_event(s, b.id) is not None
            and haversine_m(lat, lng, b.lat, b.lng) <= EXTERNAL_MAX_DISTANCE_M):
        return Viewer("nearby", device.person_id, dev_id)
    raise HTTPException(403, NO_ACCESS)


# --- Ortak parçalar ----------------------------------------------------------------

def declared_at(s: Session, b: t.Building) -> datetime | None:
    """Sakin beyanlarının son güncellenme zamanı (kroki ya da 6 aylık onay)."""
    return s.scalar(select(func.max(t.Unit.last_confirmed_at)).where(t.Unit.building_id == b.id))


def disclaimer(s: Session, b: t.Building) -> dict:
    """Komşu ekranı ve devir özetinin altındaki satır (değişiklik notu 2, madde 11)."""
    at = declared_at(s, b)
    date = local(at).strftime("%d.%m.%Y") if at else "—"
    return {"text": f"Bu bilgi sakinlerin beyanıdır · son güncelleme: {date}", "declared_at": at}


def _event_dict(ev: t.Event | None) -> dict | None:
    if ev is None:
        return None
    return {"id": ev.id, "trigger": ev.trigger_kind, "drill": ev.is_drill, "status": ev.status,
            "started_at": ev.started_at, "closed_at": ev.closed_at, "handed_over_at": ev.handed_over_at}


def _building_dict(b: t.Building, detail: bool) -> dict:
    out = {"id": b.id, "name": b.name, "floors": b.floors, "status": b.status,
           "synthetic": b.synthetic, "lat": b.lat, "lng": b.lng, "updated_at": b.updated_at}
    if detail:
        out |= {"damage": b.damage_status, "damage_text": DAMAGE_LABEL_TR.get(b.damage_status)}
    return out


def _room_name(rooms: dict[str, t.Room], room_id: str | None, sep: str = ", ") -> str:
    r = rooms.get(room_id) if room_id else None
    if r is None:
        return "Oda bilinmiyor"
    return r.name + (f"{sep}{SIDE_TR[r.side]}" if r.side else "")


def _registration(s: Session, u: t.Unit) -> dict:
    """Olay yokken komşunun ve her zaman yöneticinin gördüğü tek bilgi."""
    return {"id": u.id, "label": u.label, "floor": u.floor, "facade": u.facade,
            "title": unit_title(u), "registered": bool(unit_member_ids(s, u.id)),
            "plan_completed": u.plan_completed_at is not None}


def _room_lines(rooms: dict[str, t.Room], persons: dict[str, t.Person],
                needs: dict[str, tuple[str, ...]], pids: list[str]) -> list[str]:
    """'Yatak odası 2, arka: 1 yaşlı (yatalak)' — isim yok."""
    groups: dict[str | None, list[t.Person]] = defaultdict(list)
    for pid in pids:
        groups[persons[pid].night_room_id].append(persons[pid])
    lines = []
    for room_id, ps in sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
        who = age_summary(ps)
        tags = sorted({NEED_TR[x] for p in ps for x in needs.get(p.id, ())})
        if tags:
            who += " (" + ", ".join(tags) + ")"
        lines.append(f"{_room_name(rooms, room_id)}: {who}")
    return lines


# --- /state ------------------------------------------------------------------------

def state(s: Session, b: t.Building, viewer: Viewer, now: datetime,
          since: datetime | None = None) -> dict:
    """Soranın rolüne göre hazırlanmış bina görünümü. 'since' verilir ve o andan beri değişiklik
    yoksa yalnızca {"changed": false} döner (WebSocket yokken 5 sn'de bir sorulur)."""
    ev = active_event(s, b.id)
    if viewer.role == "team":
        access_log(s, "view_team_panel", now, b.id, account=s.get(t.Account, viewer.account_id))
    if since is not None and b.updated_at is not None and b.updated_at <= since:
        return {"changed": False, "updated_at": b.updated_at, "generated_at": now,
                "event_active": ev is not None}

    base = {
        "changed": True, "role": viewer.role, "building": _building_dict(b, viewer.role != "admin"),
        "event": _event_dict(ev), "disclaimer": disclaimer(s, b), "generated_at": now,
        "updated_at": b.updated_at,
    }
    if viewer.role == "admin":
        return base | {"detail": False, "units": [_registration(s, u) for u in b.units]}
    return base | _detail_view(s, b, viewer, ev, now)


def _detail_view(s: Session, b: t.Building, viewer: Viewer, ev: t.Event | None, now: datetime) -> dict:
    snap = snapshot(s, b.id, now)
    st = compute(snap, now)
    persons = {p.id: p for p in s.scalars(select(t.Person).where(t.Person.id.in_(list(snap.people))))}
    needs = needs_of(s, list(snap.people))
    rooms = {r.id: r for u in b.units for r in u.rooms}
    open_all = ev is not None
    mine = {h.id for h in snap.households if viewer.person_id and viewer.person_id in h.person_ids}
    my_members = {pid for h in snap.households if h.id in mine for pid in h.person_ids}
    signs = {x.household_id: x for x in life_signs(snap.external, snap.households)}

    floors: dict[int, list[dict]] = defaultdict(list)
    totals: Counter = Counter()
    for h in snap.households:
        u = snap.units[h.id]
        own = h.id in mine
        if not (open_all or own):
            floors[u.floor].append(_registration(s, u) | {"detail": False})
            continue
        sts = [st.states[pid] for pid in h.person_ids]
        for x in sts:
            totals[x.status.value] += 1
        agg = ("unregistered" if not sts else
               max((x.status.value for x in sts), key=lambda v: STATUS_SEVERITY[v]))
        members = [persons[pid] for pid in h.person_ids]
        labels = auto_labels(members) if own else {}
        unit = _registration(s, u) | {
            "detail": True, "own": own, "status": agg, "status_text": STATUS_TR[agg],
            "counts": dict(Counter(x.status.value for x in sts)),
            "people_summary": age_summary(members),
            "needs": sorted({NEED_TR[n] for p in members for n in needs.get(p.id, ())}),
            "sound": ({"heard": True, "verified": signs[h.id].verified} if h.id in signs else None),
            "persons": [],
        }
        for p in members:
            ps = st.states[p.id]
            item = {
                "id": p.id, "status": ps.status.value, "status_text": STATUS_TR[ps.status.value],
                "age_group": p.age_group, "age_text": AGE_TR[p.age_group], "has_phone": p.has_phone,
                "needs": [NEED_TR[n] for n in needs.get(p.id, ())],
                "room": _room_name(rooms, p.night_room_id) if p.night_room_id else None,
                "awaiting_confirmation": ps.awaiting_confirmation,
                "source": source_label(ps, show_name=own and _same_household(ps, my_members)),
            }
            if own:
                item |= {"display_name": p.display_name, "label": labels[p.id]}
            unit["persons"].append(item)
        floors[u.floor].append(unit)

    out: dict = {
        "detail": True, "rooms_visible": open_all,
        "totals": dict(totals),
        "floors": [{"floor": f, "units": floors[f]} for f in sorted(floors, reverse=True)],
        "priority": [], "assignments": [],
        "safety_instruction": SAFETY_TEXT if open_all else None,
    }
    if not open_all:
        return out

    hh = {h.id: h for h in snap.households}
    for item in st.priority:
        h = hh[item.household_id]
        missing = [pid for pid in h.person_ids
                   if st.states[pid].status in (Status.NO_NEWS, Status.NEEDS_HELP)]
        out["priority"].append({
            "unit_id": item.household_id, "label": snap.units[item.household_id].label,
            "title": item.label, "bucket": item.bucket, "score": round(item.score, 2),
            "E": round(item.E, 2), "V": round(item.V, 2), "Y": item.Y, "missing": item.missing,
            "reason": item.reason, "last_news_at": item.last_news_at,
            "rooms": _room_lines(rooms, persons, needs, missing),
        })
    for a in s.scalars(select(t.Alert).where(t.Alert.event_id == ev.id)):
        out["assignments"].append({"unit_id": a.unit_id, "resource": a.resource,
                                   "state": a.response or "pending", "helper": "bir komşu"})
    return out


def _same_household(ps, my_members: set[str]) -> bool:
    """Bildirenin adı yalnızca bildiren de bakanın hanesindeyse gösterilir."""
    r = ps.source
    return r is not None and r.reporter_person_id in my_members


# --- İtfaiyeye devir özeti ---------------------------------------------------------

def handover_summary(s: Session, b: t.Building, viewer: Viewer, now: datetime) -> dict:
    """Büyük yazılı özet: yalnızca 'haber yok' ve 'yardım lazım' kalanlar; kat, daire, oda,
    kişi sayısı, risk etiketi. Aktif olay yoksa 403; her çağrı access_log'a yazılır."""
    if viewer.role not in ("resident", "team"):
        raise HTTPException(403, "Devir özeti yalnızca sakinler ve ekip içindir")
    ev = active_event(s, b.id)
    if ev is None:
        raise HTTPException(403, "Devir özeti yalnızca aktif bir olay varken açılır")
    access_log(s, "view_handover", now, b.id,
               device=s.get(t.Device, viewer.device_id) if viewer.device_id else None,
               account=s.get(t.Account, viewer.account_id) if viewer.account_id else None)

    snap = snapshot(s, b.id, now)
    st = compute(snap, now)
    persons = {p.id: p for p in s.scalars(select(t.Person).where(t.Person.id.in_(list(snap.people))))}
    needs = needs_of(s, list(snap.people))
    rooms = {r.id: r for u in b.units for r in u.rooms}
    hh = {h.id: h for h in snap.households}
    signs = {x.household_id for x in life_signs(snap.external, snap.households)}
    rows = []
    for item in st.priority:
        if item.bucket == BUCKET_AWAITING:
            continue
        h = hh[item.household_id]
        u = snap.units[h.id]
        missing = [pid for pid in h.person_ids
                   if st.states[pid].status in (Status.NO_NEWS, Status.NEEDS_HELP)]
        by_room: dict[str | None, list[str]] = defaultdict(list)
        for pid in missing:
            by_room[persons[pid].night_room_id].append(pid)
        for room_id, pids in sorted(by_room.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
            risks = []
            ages = Counter(persons[p].age_group for p in pids)
            for a in ("baby", "child", "elderly"):
                if ages[a]:
                    risks.append(f"{ages[a]} {AGE_TR[a]}")
            for p in pids:
                risks += [NEED_TR[x] for x in needs.get(p, ()) if x != "pet"]
            if any("pet" in needs.get(p, ()) for p in pids):
                risks.append("evcil hayvan")
            helps = any(st.states[p].status == Status.NEEDS_HELP for p in pids)
            if helps:
                risks.insert(0, "YARDIM İSTEDİ")
            if h.id in signs:
                risks.append("ses duyuldu")
            rows.append({
                "floor": u.floor, "unit": u.label, "facade": u.facade,
                "room": _room_name(rooms, room_id, sep=" — "), "people": len(pids),
                "status": "needs_help" if helps else "no_news",
                "risk": ", ".join(risks) or "—",
            })
    return {
        "building": {"name": b.name, "address": f"{b.neighborhood}, {b.street} {b.door_no}, "
                                                f"{b.district}/{b.province}",
                     "damage_text": DAMAGE_LABEL_TR.get(b.damage_status), "synthetic": b.synthetic},
        "generated_at": now, "event": _event_dict(ev),
        "missing_people": sum(r["people"] for r in rows),
        "rows": rows,
        "disclaimer": disclaimer(s, b),
    }


def claim_handover(s: Session, b: t.Building, account: t.Account, now: datetime) -> dict:
    """Ekip binayı devraldı olarak işaretler."""
    ev = active_event(s, b.id)
    if ev is None:
        raise HTTPException(403, "Aktif olay yok")
    ev.handed_over_at = ev.handed_over_at or now
    audit(s, f"account:{account.id}", "team_handover", now, b.id)
    return handover_summary(s, b, Viewer("team", account_id=account.id), now)


# --- Bina dışı görünümler ----------------------------------------------------------

def nearby_buildings(s: Session, lat: float, lng: float, now: datetime) -> list[dict]:
    out = []
    for b in s.scalars(select(t.Building)):
        d = haversine_m(lat, lng, b.lat, b.lng)
        if d > NEARBY_LIST_RADIUS_M:
            continue
        ev = active_event(s, b.id)
        summary = None
        if ev is not None:
            st = compute(snapshot(s, b.id, now), now)
            c = Counter(x.status.value for x in st.states.values())
            summary = {"no_news": c["no_news"], "needs_help": c["needs_help"],
                       "probably_safe": c["probably_safe"], "safe": c["safe"] + c["outside"]}
        out.append({
            "id": b.id, "name": b.name, "lat": b.lat, "lng": b.lng, "distance_m": round(d),
            "status": b.status, "event_active": ev is not None, "summary": summary,
            "damage": b.damage_status, "damage_text": DAMAGE_LABEL_TR.get(b.damage_status),
            "can_report": d <= EXTERNAL_MAX_DISTANCE_M,
        })
    out.sort(key=lambda x: x["distance_m"])
    return out


def city_map(s: Session, account: t.Account, now: datetime) -> dict:
    """Ekip paneli: yalnızca aktif olay varken açılır, erişim access_log'a yazılır."""
    if not any_active_event(s):
        raise HTTPException(403, TEAM_NEEDS_EVENT)
    access_log(s, "view_team_panel", now, None, account=account)
    inputs = []
    for b in s.scalars(select(t.Building)):
        ev = active_event(s, b.id)
        ext = list(s.scalars(select(t.ExternalReport).where(t.ExternalReport.building_id == b.id)))
        if ev is None and not ext and not b.damage_status:
            continue
        st = compute(snapshot(s, b.id, now), now)
        inputs.append(BuildingInput(b.id, b.name, b.lat, b.lng, tuple(st.priority),
                                    b.damage_status, len(ext)))
    window = now - timedelta(hours=72)
    unreg_rows = list(s.scalars(select(t.ExternalReport).where(
        t.ExternalReport.building_id.is_(None), t.ExternalReport.ts > window)))
    unreg = unregistered_events(_ext(r) for r in unreg_rows)
    all_ext = [_ext(r) for r in s.scalars(select(t.ExternalReport).where(t.ExternalReport.ts > window))]
    flagged = flagged_ids(all_ext)
    items = city_ranking(inputs, unreg)
    return {
        "items": [i.__dict__ | {"score": round(i.score, 2)} for i in items],
        "flagged_reports": [
            {"id": r.id, "device_id": r.device_id, "kind": r.kind, "building_id": r.building_id,
             "ts": r.ts, "lat": r.lat, "lng": r.lon}
            for r in all_ext if r.id in flagged
        ],
        "generated_at": now,
    }


def _ext(r: t.ExternalReport) -> ExtReport:
    return ExtReport(r.id, r.device_id or "", r.kind, r.ts, r.lat, r.lng, r.building_id, r.source,
                     r.floor, r.facade, r.count)


__all__ = ["Viewer", "viewer_for", "state", "handover_summary", "claim_handover",
           "nearby_buildings", "city_map", "disclaimer", "BuildingSnapshot"]
