"""Yoklama: POST /reports, rol bazlı /state, itfaiye devir özeti, kaynak uyarıları, ekip paneli."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from algorithm.engine.config import ALERT_TIMEOUT_SEC
from app.core import clock
from app.models import tables as t
from app.core.deps import current_device, get_db, now, optional_account, optional_device, team_account
from app.schemas.requests import AlertResponseIn, SyncIn

from app.services import rollcall as svc
from app.services import views
from app.services.common import age_summary, get_or_404, unit_title
from app.services.household import require_person
from ._notify import changed

router = APIRouter(tags=["yoklama"])


@router.post("/reports", summary="Kuyruktaki bildirimleri topluca gönder")
def reports(data: SyncIn, request: Request, tasks: BackgroundTasks,
            device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    """İmzalı bildirimler alınır. Daha önce görülen id'ler yok sayılır; her biri için
    accepted / duplicate / rejected döner. Rol sunucuda belirlenir. Sonra B ve D çalışır ve
    binadaki telefonlara WebSocket ile yeni durum itilir."""
    out = svc.sync(s, device, data, now())
    s.commit()
    changed(request, tasks, s, out["affected_buildings"], "reports")
    return out


@router.get("/buildings/{building_id}/state", summary="Bina durumu (soranın rolüne göre)")
def state(building_id: str, since: datetime | None = Query(default=None),
          lat: float | None = Query(default=None, ge=-90, le=90),
          lng: float | None = Query(default=None, ge=-180, le=180),
          device: t.Device | None = Depends(optional_device),
          account: t.Account | None = Depends(optional_account), s: Session = Depends(get_db)):
    """Aynı hane: isimler, odalar, özel durumlar. Komşu (aktif olayda): kat, daire, oda, yaş
    grupları, özel durumlar; isim yok. Komşu (olay yokken) ve yönetici: yalnızca kayıt durumu.
    `since` verilirse ve o andan beri değişiklik yoksa `{"changed": false}` döner."""
    n = now()
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    viewer = views.viewer_for(s, b, device, account, lat, lng)
    out = views.state(s, b, viewer, n, clock.as_utc(since) if since else None)
    s.commit()
    return out


@router.get("/buildings/{building_id}/handover", summary="İtfaiyeye devir özeti (büyük yazılı)")
def handover(building_id: str, device: t.Device | None = Depends(optional_device),
             account: t.Account | None = Depends(optional_account), s: Session = Depends(get_db)):
    """Yalnızca 'haber yok' ve 'yardım lazım' kalanlar. Aktif olay yoksa 403. Her çağrı
    access_log'a yazılır."""
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    viewer = views.viewer_for(s, b, device, account, None, None)
    out = views.handover_summary(s, b, viewer, now())
    s.commit()
    return out


@router.post("/buildings/{building_id}/handover/claim", summary="Ekip binayı devraldı")
def handover_claim(building_id: str, request: Request, tasks: BackgroundTasks,
                   account: t.Account = Depends(team_account), s: Session = Depends(get_db)):
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    out = views.claim_handover(s, b, account, now())
    s.commit()
    changed(request, tasks, s, [b.id], "handover")
    return out


@router.get("/me/alerts", summary="Bana gelen kaynak uyarıları")
def my_alerts(device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    pid = require_person(device)
    n = now()
    out = []
    for a in s.scalars(select(t.Alert).where(t.Alert.person_id == pid, t.Alert.response.is_(None))):
        left = ALERT_TIMEOUT_SEC - (n - a.sent_at).total_seconds()
        if left <= 0:
            continue
        unit = s.get(t.Unit, a.unit_id)
        members = [s.get(t.Person, m) for m in
                   s.scalars(select(t.PersonUnit.person_id).where(t.PersonUnit.unit_id == unit.id))]
        out.append({"id": a.id, "resource": a.resource, "unit_id": unit.id,
                    "building": {"id": unit.building_id, "name": unit.building.name},
                    "text": f"{unit_title(unit)} · {age_summary(m for m in members if m)}",
                    "expires_at": a.sent_at + timedelta(seconds=ALERT_TIMEOUT_SEC),
                    "seconds_left": int(left)})
    s.commit()
    return out


@router.post("/alerts/{alert_id}/respond", summary="Kaynak uyarısını kabul / ret")
def respond(alert_id: str, data: AlertResponseIn, request: Request, tasks: BackgroundTasks,
            device: t.Device = Depends(current_device), s: Session = Depends(get_db)):
    a = get_or_404(s, t.Alert, alert_id, "Uyarı bulunamadı")
    svc.respond_alert(s, a, require_person(device), data.accept, now())
    s.commit()
    changed(request, tasks, s, [s.get(t.Unit, a.unit_id).building_id], "alert")
    return {"id": a.id, "response": a.response}


@router.get("/team/buildings/{building_id}", summary="Ekip paneli: bina durumu (aktif olayda)")
def team_view(building_id: str, account: t.Account = Depends(team_account), s: Session = Depends(get_db)):
    b = get_or_404(s, t.Building, building_id, "Bina bulunamadı")
    viewer = views.viewer_for(s, b, None, account, None, None)
    out = views.state(s, b, viewer, now())
    s.commit()
    return out
