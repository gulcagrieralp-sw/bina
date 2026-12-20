"""Kimlik: cihaz kaydı, daire koduyla katılma, yönetici girişi, /me."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.orm import Session

from app.models import tables as t
from app.core.deps import (
    ACCOUNT_TOKEN_TTL,
    DEVICE_TOKEN_TTL,
    current_device,
    get_db,
    get_settings,
    now,
)
from app.schemas.requests import DeviceRegisterIn, JoinIn, MagicLinkIn, VerifyIn
from app.core.security import make_token
from app.core.settings import Settings

from app.services import buildings as svc_b
from app.services import household as svc_h
from app.services import identity as svc
from ._notify import changed

router = APIRouter(tags=["kimlik"])


@router.post("/devices/register", summary="Cihaz anahtarını kaydet (ilk açılış)")
def register_device(data: DeviceRegisterIn, s: Session = Depends(get_db),
                    settings: Settings = Depends(get_settings)):
    device = svc.register_device(s, data.public_key, now())
    s.commit()
    return {"device_id": device.id,
            "device_token": make_token(settings.secret_key, "device", device.id, DEVICE_TOKEN_TTL)}


@router.post("/join", summary="Daire koduyla katıl")
def join(data: JoinIn, request: Request, tasks: BackgroundTasks,
         device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    unit, person = svc.join(s, device, data.code, now())
    s.commit()
    b = unit.building
    changed(request, tasks, s, [b.id], "join")
    return {"person_id": person.id, "unit_id": unit.id, "label": unit.label,
            "building": {"id": b.id, "name": b.name, "status": b.status},
            "is_responsible": unit.responsible_person_id == person.id}


@router.post("/auth/magic-link", status_code=202, summary="Yönetici giriş bağlantısı iste")
def magic_link(data: MagicLinkIn, s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    link = svc.request_magic_link(s, settings, data.email, now())
    s.commit()
    out = {"sent": True, "message": "Giriş bağlantısı gönderildi."}
    if link and settings.demo_mode:
        out["dev_link"] = link   # demo: e-posta yerine konsol; bağlantı burada da döner
    return out


@router.post("/auth/verify", summary="Giriş bağlantısını doğrula")
def verify(data: VerifyIn, s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    account = svc.verify_magic_link(s, data.token, now())
    s.commit()
    return {"account_token": make_token(settings.secret_key, "account", account.id, ACCOUNT_TOKEN_TTL),
            "account": {"id": account.id, "email": account.email, "role": account.role}}


@router.get("/me", summary="Bu cihazın kişisi, daireleri ve hanesi")
def me(device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    n = now()
    svc_b.process_vacates(s, n)
    out = svc_h.me(s, device, n)
    s.commit()
    return out
