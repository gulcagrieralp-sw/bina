"""Demo uçları: yalnızca BK_DEMO=1 iken açılır. /demo/reset her provayı aynı başlangıçtan başlatır."""

from __future__ import annotations

import json
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.models import tables as t
from app.core.db import reset_db
from app.core.deps import DEVICE_TOKEN_TTL, get_db, get_settings, now
from app.schemas.requests import ClockIn, QuakeIn, Strict
from app.core.security import canonical_jwk, make_token
from app.core.seed import load_seed
from app.core.settings import Settings

from app.services.rollcall import evaluate_auto
from ._notify import changed

router = APIRouter(prefix="/demo", tags=["demo"])


class ClaimIn(Strict):
    device_id: str = Field(min_length=4)
    public_key: dict


@router.post("/reset", summary="Demo verisini baştan yükle")
def reset(request: Request, settings: Settings = Depends(get_settings)):
    engine = request.app.state.engine
    reset_db(engine)
    with request.app.state.factory() as s:
        demo_now = load_seed(s)
        s.commit()
    clock.start_from(demo_now)
    return {"reset": True, "demo_time": demo_now, "synthetic": True}


@router.post("/quake", summary="Sahte resmi deprem bildirimi")
def quake(data: QuakeIn, request: Request, tasks: BackgroundTasks, s: Session = Depends(get_db)):
    from algorithm.engine.trigger import QuakeNotice

    n = now()
    s.add(t.QuakeNotice(id=f"q-{secrets.token_hex(4)}", magnitude=data.magnitude, lat=data.lat,
                        lng=data.lng, ts=n))
    s.flush()
    notice = [QuakeNotice(data.magnitude, data.lat, data.lng, n)]
    started = [b.id for b in s.scalars(select(t.Building).where(t.Building.status == "verified"))
               if evaluate_auto(s, b, n, notice)]
    s.commit()
    changed(request, tasks, s, started, "event_started")
    return {"events_started": started}


@router.post("/clock", summary="Demo saatini ileri al")
def advance(data: ClockIn):
    clock.advance(timedelta(minutes=data.advance_minutes))
    return {"now": clock.now()}


@router.post("/claim-device", summary="Seed cihazına anahtar bağla (simülatör)")
def claim(data: ClaimIn, s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    device = s.get(t.Device, data.device_id)
    if device is None:
        raise HTTPException(404, "Cihaz bulunamadı")
    try:
        device.public_key = json.dumps(canonical_jwk(data.public_key), sort_keys=True)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    s.commit()
    return {"device_id": device.id, "person_id": device.person_id,
            "device_token": make_token(settings.secret_key, "device", device.id, DEVICE_TOKEN_TTL)}


@router.get("/now")
def demo_now():
    return {"now": clock.now()}
