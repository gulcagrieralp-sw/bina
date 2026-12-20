"""Yönetici: bina adresi, bina krokisi, daire kodları, boşaltma, olay (yoklama/tatbikat)."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import tables as t
from app.core.deps import admin_account, current_device, get_db, now
from app.schemas.requests import AddressIn, BuildingIn, EventIn

from app.services import buildings as svc
from app.services import rollcall as svc_rc
from app.services.common import get_or_404, require_building_admin
from app.services.household import require_person
from ._notify import changed

router = APIRouter(tags=["bina"])


@router.get("/buildings/lookup", summary="Adres kontrolü: boş / taslak / doğrulanmış")
def lookup(province: str = Query(min_length=2), district: str = Query(min_length=2),
           neighborhood: str = Query(min_length=2), street: str = Query(min_length=2),
           door_no: str = Query(min_length=1), lat: float | None = Query(default=None, ge=-90, le=90),
           lng: float | None = Query(default=None, ge=-180, le=180),
           _: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    addr = AddressIn(province=province, district=district, neighborhood=neighborhood,
                     street=street, door_no=door_no)
    out = svc.lookup(s, addr, lat, lng, now())
    s.commit()
    return out


@router.post("/buildings", status_code=201, summary="Bina ve krokisini oluştur (taslak)")
def create(data: BuildingIn, account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    n = now()
    b = svc.create_building(s, account, data, n)
    s.commit()
    return {"id": b.id, "name": b.name, "status": b.status, "expires_at": b.expires_at,
            "units": svc.admin_units(s, b, n)}


@router.get("/buildings/mine", summary="Yönettiğim binalar")
def mine(account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    n = now()
    svc.expire_drafts(s, n)
    s.commit()
    return [{"id": b.id, "name": b.name, "status": b.status, "expires_at": b.expires_at,
             "units": len(b.units)}
            for b in s.scalars(select(t.Building).where(t.Building.admin_account_id == account.id))]


@router.get("/buildings/{building_id}/units", summary="Daire kodları ve kayıt durumu (oda bilgisi yok)")
def units(building_id: str, account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    n = now()
    svc.process_vacates(s, n)
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    require_building_admin(b, account)
    out = svc.admin_units(s, b, n)
    s.commit()
    return {"building": {"id": b.id, "name": b.name, "status": b.status, "expires_at": b.expires_at},
            "units": out}


def _admin_unit(s: Session, unit_id: str, account: t.Account) -> t.Unit:
    unit = get_or_404(s, t.Unit, unit_id, "Daire bulunamadı")
    require_building_admin(unit.building, account)
    return unit


@router.post("/units/{unit_id}/regenerate-code", summary="Daire kodunu yenile")
def regenerate(unit_id: str, account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    unit = _admin_unit(s, unit_id, account)
    code = svc.regenerate_code(s, unit, account, now())
    s.commit()
    return {"unit_id": unit.id, "code": code}


@router.post("/units/{unit_id}/vacate", status_code=202, summary="Daireyi boşalt (48 saat bekler)")
def vacate(unit_id: str, request: Request, tasks: BackgroundTasks,
           account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    unit = _admin_unit(s, unit_id, account)
    vr = svc.request_vacate(s, unit, account, now())
    s.commit()
    changed(request, tasks, s, [unit.building_id], "vacate_requested")
    return {"id": vr.id, "unit_id": unit.id, "effective_at": vr.effective_at, "status": vr.status}


@router.post("/vacate-requests/{request_id}/object", summary="Boşaltmaya itiraz et (daire sakini)")
def object_vacate(request_id: str, device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    vr = get_or_404(s, t.VacateRequest, request_id, "Boşaltma isteği bulunamadı")
    svc.object_vacate(s, vr, require_person(device), now())
    s.commit()
    return {"id": vr.id, "status": vr.status}


@router.post("/buildings/{building_id}/events", status_code=201, summary="Elle olay ya da tatbikat başlat")
def start_event(building_id: str, data: EventIn, request: Request, tasks: BackgroundTasks,
                account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    """Tatbikat da aktif olaydır: oda ayrıntısı komşulara açılır. 6 aylık kontrolle birleştirilebilir."""
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    require_building_admin(b, account)
    ev = svc_rc.manual_event(s, b, account, data.drill, now())
    s.commit()
    changed(request, tasks, s, [b.id], "event_started")
    return {"id": ev.id, "trigger": ev.trigger_kind, "drill": ev.is_drill, "status": ev.status,
            "started_at": ev.started_at}


@router.post("/buildings/{building_id}/events/close", summary="Olayı kapat")
def close_event(building_id: str, request: Request, tasks: BackgroundTasks,
                account: t.Account = Depends(admin_account), s: Session = Depends(get_db)):
    """Kapanınca oda ve kişi ayrıntısı komşulara kapanır. Bildirimler 90 gün sonra anonimleştirilir."""
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    require_building_admin(b, account)
    ev = svc_rc.close_event(s, b, account, now())
    s.commit()
    changed(request, tasks, s, [b.id], "event_closed")
    return {"id": ev.id, "status": ev.status, "closed_at": ev.closed_at}
