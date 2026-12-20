"""Hane: profil, kroki, telefonsuz kişi, özel durumlar, sağlık onayı, hesabı silme, ayrılma,
bulunduğum yer, misafir, 6 aylık kontrol."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.orm import Session

from app.models import tables as t
from app.core.deps import current_device, get_db, now
from app.schemas.requests import GuestIn, HealthConsentIn, NeedsIn, PlacementIn, PlanIn, ProfileIn

from app.services import household as svc
from app.services.common import person_building_ids
from ._notify import changed

router = APIRouter(tags=["hane"])


def _notify(request: Request, tasks: BackgroundTasks, s: Session, unit_id: str, reason: str) -> None:
    unit = s.get(t.Unit, unit_id)
    if unit is not None:
        changed(request, tasks, s, [unit.building_id], reason)


@router.put("/me/profile", summary="Yaş grubum, ismim (isteğe bağlı), odam, kaynaklarım")
def profile(data: ProfileIn, request: Request, tasks: BackgroundTasks,
            device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    p = svc.update_profile(s, svc.require_person(device), data)
    s.commit()
    changed(request, tasks, s, person_building_ids(s, p.id), "profile")
    return svc.person_public(s, p)


@router.post("/persons/{person_id}/needs", summary="Özel durumlar (yatalak, tekerlekli sandalye, oksijen, evcil hayvan)")
def needs(person_id: str, data: NeedsIn, request: Request, tasks: BackgroundTasks,
          device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    """Kişinin özel durumlarının tamamını yazar. İlk üçü sağlık bilgisidir: kişinin
    health_consent_at alanı boşsa 422 döner. Evcil hayvan için onay gerekmez."""
    out = svc.set_needs(s, svc.require_person(device), person_id, data)
    s.commit()
    changed(request, tasks, s, person_building_ids(s, person_id), "needs")
    return {"person_id": person_id, "needs": out}


@router.post("/me/health-consent", summary="Sağlık bilgisi onayı (ver / geri çek)")
def health_consent(data: HealthConsentIn, request: Request, tasks: BackgroundTasks,
                   device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    """Onay ekranından çağrılır; zaman damgasını yazar. Geri çekilirse sağlık kayıtları silinir.
    Telefonsuz hane üyesi için person_id verilir."""
    p = svc.health_consent(s, svc.require_person(device), data, now())
    s.commit()
    changed(request, tasks, s, person_building_ids(s, p.id), "health_consent")
    return {"person_id": p.id, "health_consent_at": p.health_consent_at,
            "needs": svc.person_public(s, p)["needs"]}


@router.delete("/me", summary="Hesabımı sil")
def delete_me(request: Request, tasks: BackgroundTasks,
              device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    """Kişi, cihaz ve sağlık kayıtları silinir. Kişinin bildirimleri anonimleştirilir:
    kişi ve cihaz alanı boşalır, durum ve zaman kalır."""
    buildings = person_building_ids(s, device.person_id) if device.person_id else set()
    out = svc.delete_me(s, device, now())
    s.commit()
    changed(request, tasks, s, buildings, "member_deleted")
    return out


@router.put("/units/{unit_id}/plan", summary="Hane krokisi: oda tarafları ve telefonsuz kişiler")
def plan(unit_id: str, data: PlanIn, request: Request, tasks: BackgroundTasks,
         device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    svc.update_plan(s, svc.require_person(device), unit_id, data, now())
    s.commit()
    _notify(request, tasks, s, unit_id, "plan")
    return svc.me(s, device, now())


@router.post("/units/{unit_id}/leave", summary="Bu daireden ayrıldım")
def leave(unit_id: str, request: Request, tasks: BackgroundTasks,
          device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    svc.leave(s, svc.require_person(device), unit_id, now())
    s.commit()
    _notify(request, tasks, s, unit_id, "leave")
    return {"left": unit_id}


@router.delete("/units/{unit_id}/persons/{person_id}", summary="Telefonsuz kişiyi haneden çıkar")
def remove(unit_id: str, person_id: str, request: Request, tasks: BackgroundTasks,
           device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    svc.remove_phoneless(s, svc.require_person(device), unit_id, person_id, now())
    s.commit()
    _notify(request, tasks, s, unit_id, "member_removed")
    return {"removed": person_id}


@router.post("/me/placement", summary="Şu an neredesin?")
def placement(data: PlacementIn, device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    p = svc.set_placement(s, svc.require_person(device), data, now())
    s.commit()
    return {"mode": p.active_mode, "unit_id": p.active_unit_id, "until": p.active_until,
            "selected_at": p.active_selected_at}


@router.post("/units/{unit_id}/guests", status_code=201, summary="Misafirim var")
def guests(unit_id: str, data: GuestIn, request: Request, tasks: BackgroundTasks,
           device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    g = svc.add_guests(s, svc.require_person(device), unit_id, data, now())
    s.commit()
    _notify(request, tasks, s, unit_id, "guests")
    return {"id": g.id, "count": g.count, "until": g.until}


@router.post("/households/{unit_id}/confirm", summary="6 aylık kontrol: hane bilgileri güncel")
def confirm(unit_id: str, request: Request, tasks: BackgroundTasks,
            device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    unit = svc.confirm(s, svc.require_person(device), unit_id, now())
    s.commit()
    _notify(request, tasks, s, unit_id, "confirmed")
    return {"unit_id": unit.id, "last_confirmed_at": unit.last_confirmed_at,
            "next_check_at": unit.next_check_at}
