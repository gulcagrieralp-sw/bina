"""Bina dışından: yakınımdaki binalar, dış bildirim, kayıtsız bina olayı, şehir haritası."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy.orm import Session

from app.models import tables as t
from app.core.deps import current_device, get_db, now, optional_account, team_account
from app.schemas.requests import ExternalIn

from app.services import field as svc
from app.services import views
from app.services.common import get_or_404
from ._notify import changed

router = APIRouter(tags=["dış bildirim"])


@router.get("/nearby-buildings", summary="300 m içindeki kayıtlı binalar ve özet durumları")
def nearby(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180),
           _: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    out = views.nearby_buildings(s, lat, lng, now())
    s.commit()
    return out


@router.post("/buildings/{building_id}/external-reports", status_code=201,
             summary="Binaya dış bildirim (konum ve zaman kontrolüyle)")
def external(building_id: str, data: ExternalIn, request: Request, tasks: BackgroundTasks,
             device: t.Device = Depends(current_device),
             account: t.Account | None = Depends(optional_account), s: Session = Depends(get_db)):
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    out = svc.submit(s, device, account, b, data, now())
    s.commit()
    changed(request, tasks, s, [b.id], "external_report")
    return out


@router.post("/unregistered-reports", status_code=201, summary="Kayıtsız bina için hasar bildirimi")
def unregistered(data: ExternalIn, device: t.Device = Depends(current_device),
          account: t.Account | None = Depends(optional_account), s: Session = Depends(get_db)):
    out = svc.submit(s, device, account, None, data, now())
    s.commit()
    return out


@router.get("/city-map", summary="Ekip paneli: öncelikli bina listesi (aktif olayda)")
def city(account: t.Account = Depends(team_account), s: Session = Depends(get_db)):
    out = views.city_map(s, account, now())
    s.commit()
    return out
