"""Entegrasyon durumu, yoklama bildirimi kayıtları ve geliştirme simülasyonu (/v1).

- `GET /v1/system/integrations`: deprem akışı ve push sağlayıcısının GERÇEK durumu. Arayüz
  "bağlı değil" bilgisini buradan alır; hiçbir sağlayıcı bağlıymış gibi gösterilmez.
- `GET .../events/{event_id}/notifications`: yöneticiye bildirim denemelerinin sonucu.
- `POST /v1/dev/buildings/{id}/simulated-trigger`: YALNIZCA BK_ENV=development ve
  BK_DEV_AUTH=1 iken uygulamaya eklenir. Olayı "simulated_official" kaynağıyla, is_simulated
  işaretli açar; yinelenen tetikleme kontrolünü denemek içindir.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.service import trigger_rollcall
from app.auth.deps import AuthContext, auth_now, current_auth
from app.auth.policy import Action, Grant, building_permission
from app.core.deps import get_db
from app.models import Event, EventKind, NotificationDispatch, TriggerSource
from app.schemas.rollcall_v1 import DispatchOut, EventStartOut

router = APIRouter(prefix="/v1", tags=["bildirim ve entegrasyon (v1)"])
dev_router = APIRouter(prefix="/v1/dev", tags=["kimlik (yalnızca geliştirme)"])


class ProviderStatus(BaseModel):
    provider: str
    status: Literal["not_connected", "not_configured", "dev_log_only", "connected"]
    note: str


class IntegrationsOut(BaseModel):
    quake_feed: ProviderStatus
    push: ProviderStatus


@router.get("/system/integrations", response_model=IntegrationsOut,
            summary="Deprem akışı ve push bildiriminin gerçek bağlantı durumu")
def integrations(request: Request, ctx: AuthContext = Depends(current_auth)):
    feed, push = request.app.state.quake_feed, request.app.state.push
    return IntegrationsOut(
        quake_feed=ProviderStatus(
            provider=feed.name, status="connected" if feed.configured else "not_connected",
            note=("Gerçek deprem verisi akışı bağlı değil; olay yalnızca elle başlatılır."
                  if not feed.configured else "")),
        push=ProviderStatus(
            provider=push.name,
            status=("connected" if push.configured
                    else "dev_log_only" if push.name == "log" else "not_configured"),
            note=("Push bildirimi telefona gitmez; yalnızca geliştirme konsoluna yazılır."
                  if push.name == "log" else
                  "Push sağlayıcısı yapılandırılmamış; telefonlara bildirim gitmez."
                  if not push.configured else "")))


@router.get("/buildings/{building_id}/events/{event_id}/notifications",
            response_model=list[DispatchOut],
            summary="Yönetici: olayın yoklama bildirimi denemeleri ve sonuçları")
def event_notifications(building_id: str, event_id: str,
                        grant: Grant = Depends(building_permission(Action.EVENT_MANAGE)),
                        s: Session = Depends(get_db)):
    ev = s.get(Event, event_id)
    if ev is None or ev.building_id != grant.building.id:
        raise HTTPException(404, "Olay bulunamadı")
    return list(s.scalars(select(NotificationDispatch)
                          .where(NotificationDispatch.event_id == ev.id)
                          .order_by(NotificationDispatch.attempted_at)))


class SimulatedTriggerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: EventKind = EventKind.EARTHQUAKE
    external_ref: str = Field(min_length=1, max_length=100,
                              description="Simüle deprem kimliği; aynı kimlik tekrar olay açmaz")


@dev_router.post("/buildings/{building_id}/simulated-trigger", response_model=EventStartOut,
                 status_code=201,
                 summary="GELİŞTİRME: resmî tetiklemeyi simüle et (gerçek akış değildir)")
def simulated_trigger(building_id: str, data: SimulatedTriggerIn, request: Request,
                      response: Response,
                      grant: Grant = Depends(building_permission(Action.EVENT_MANAGE)),
                      ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    if not request.app.state.settings.dev_auth_enabled:   # ikinci savunma hattı
        raise HTTPException(404, "Not Found")
    res = trigger_rollcall(s, grant.building, kind=data.kind,
                           source=TriggerSource.SIMULATED_OFFICIAL, is_simulated=True,
                           external_ref=data.external_ref, push=request.app.state.push,
                           now=auth_now(), started_by_user_id=ctx.user.id)
    out = EventStartOut.model_validate(res.event)
    if res.created:
        out.notification = DispatchOut.model_validate(res.dispatch)
    else:
        response.status_code = 200   # yinelenen tetikleme: var olan olay, bildirim yok
    return out
