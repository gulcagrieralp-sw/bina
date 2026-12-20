"""Olay tetikleme ve yoklama bildirimi servis sınırı.

Tek giriş noktası `trigger_rollcall()`: kim tetiklerse tetiklesin (yönetici elle, geliştirme
simülasyonu, ileride resmî deprem akışı) olay buradan açılır ve bildirim buradan denenir.

Yinelenen tetikleme kontrolü (sırasıyla):
1. `external_ref` verildiyse ve bu binada aynı kaynak + aynı kimlikle olay zaten varse (açık ya
   da kapalı) → o olay döner, yeni olay açılmaz, bildirim TEKRAR GÖNDERİLMEZ.
2. Binada aktif olay varsa → o olay döner (created=False), bildirim tekrar gönderilmez.
3. Aynı anda iki istek gelirse veritabanı engeller (binada tek aktif olay ve
   building+kaynak+external_ref benzersiz indeksleri); kaybeden istek var olan olayı döner.

Bildirim gönderilemezse:
- Olay yine de açılır ve açık kalır (yoklama uygulama açılınca görülür).
- Her deneme `notification_dispatches` tablosuna yazılır: sağlayıcı, durum
  (not_configured / no_recipients / dev_logged / sent / partial / failed), alıcı sayısı,
  kısa hata. Alıcı listesi, belirteç ve kişisel veri yazılmaz.
- Otomatik yeniden deneme YOKTUR (gerçek sağlayıcı bağlanınca eklenmeli; bkz. docs).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Apartment,
    Building,
    DispatchStatus,
    Event,
    EventKind,
    EventStatus,
    Household,
    HouseholdMember,
    NotificationDispatch,
    PushDevice,
    TriggerSource,
)

from . import messages
from .providers import PushProvider, PushResult

log = logging.getLogger("bina_karti.alerts")


@dataclass(frozen=True)
class TriggerResult:
    event: Event
    created: bool                              # False: yinelenen tetikleme, var olan olay
    dispatch: NotificationDispatch | None      # yalnızca yeni olayda


def _existing(s: Session, building_id: str, source: TriggerSource,
              external_ref: str | None) -> Event | None:
    if external_ref is not None:
        ev = s.scalar(select(Event).where(Event.building_id == building_id,
                                          Event.trigger_source == source,
                                          Event.external_ref == external_ref))
        if ev is not None:
            return ev
    return s.scalar(select(Event).where(Event.building_id == building_id,
                                        Event.status == EventStatus.ACTIVE))


def recipients(s: Session, building_id: str) -> list[str]:
    """Binada hesabı olan, hanesinden ayrılmamış sakinlerin kullanıcı kimlikleri (tekil)."""
    return sorted(set(s.scalars(
        select(HouseholdMember.user_id)
        .join(Household, Household.id == HouseholdMember.household_id)
        .join(Apartment, Apartment.id == Household.apartment_id)
        .where(Apartment.building_id == building_id, HouseholdMember.left_at.is_(None),
               HouseholdMember.user_id.is_not(None)))))


def device_tokens(s: Session, user_ids: list[str]) -> list[str]:
    """Kullanıcıların etkin (devre dışı bırakılmamış) push belirteçleri."""
    if not user_ids:
        return []
    return list(s.scalars(select(PushDevice.token).where(
        PushDevice.user_id.in_(user_ids), PushDevice.disabled_at.is_(None))
        .order_by(PushDevice.created_at)))


def dispatch_rollcall(s: Session, ev: Event, push: PushProvider,
                      now: datetime) -> NotificationDispatch:
    """Bildirimi dener ve sonucu kaydeder. Hiçbir durumda istisna fırlatmaz.

    Alıcılar: binada hesabı olan, hanesinden ayrılmamış sakinlerin kayıtlı cihazları.
    Sağlayıcı geçersiz dediği belirteçler devre dışı bırakılır."""
    users = recipients(s, ev.building_id)
    tokens = device_tokens(s, users)
    msg = messages.rollcall_started(ev.id, ev.building_id, ev.kind)
    if not users:
        result = PushResult(DispatchStatus.NO_RECIPIENTS)
    elif not tokens and push.configured:
        result = PushResult(DispatchStatus.NO_RECIPIENTS,
                            error="Sakinlerin hiçbirinin kayıtlı bildirim cihazı yok.")
    else:
        try:
            result = push.send(tokens, msg)
        except Exception as e:   # sağlayıcı hatası olayı düşürmemeli
            log.exception("Yoklama bildirimi gönderilemedi (olay %s)", ev.id)
            result = PushResult(DispatchStatus.FAILED, failed=len(tokens),
                                error=f"{type(e).__name__}: sağlayıcı hatası"[:200])
    if result.invalid_tokens:
        for dev in s.scalars(select(PushDevice).where(
                PushDevice.token.in_(result.invalid_tokens))):
            dev.disabled_at, dev.updated_at = now, now
    n = len(tokens)
    delivered = min(result.delivered, n)
    d = NotificationDispatch(
        event_id=ev.id, channel="push", template=messages.TEMPLATE, provider=push.name,
        status=result.status, recipient_count=n, user_count=len(users),
        delivered_count=delivered, failed_count=min(result.failed, n - delivered),
        error=(result.error or None) and result.error[:200], attempted_at=now,
        created_at=now, updated_at=now)
    s.add(d)
    s.commit()
    return d


def trigger_rollcall(s: Session, building: Building, *, kind: EventKind,
                     source: TriggerSource, push: PushProvider, now: datetime,
                     started_by_user_id: str | None = None, external_ref: str | None = None,
                     is_simulated: bool = False) -> TriggerResult:
    old = _existing(s, building.id, source, external_ref)
    if old is not None:
        return TriggerResult(old, created=False, dispatch=None)
    ev = Event(building_id=building.id, kind=kind, trigger_source=source,
               is_simulated=is_simulated, status=EventStatus.ACTIVE,
               started_by_user_id=started_by_user_id, external_ref=external_ref,
               started_at=now, created_at=now, updated_at=now)
    s.add(ev)
    try:
        s.commit()
    except IntegrityError:   # eşzamanlı tetikleme: diğer istek önce açtı
        s.rollback()
        old = _existing(s, building.id, source, external_ref)
        if old is None:
            raise
        return TriggerResult(old, created=False, dispatch=None)
    return TriggerResult(ev, created=True, dispatch=dispatch_rollcall(s, ev, push, now))
