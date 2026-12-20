"""Yoklama bildiriminin metni.

Kural: bildirim içeriğinde kişisel veri YOKTUR — isim, telefon, adres, bina adı, daire
numarası, sağlık bilgisi yazılmaz. Kilit ekranında başkası görebilir ve push sağlayıcısının
sunucularından geçer. Telefon, `event_id` ve `building_id` (anlamsız kimlikler) ile yoklama
ekranını açar; ayrıntıyı giriş yapmış kullanıcı olarak API'den çeker.
"""

from __future__ import annotations

from app.models import EventKind

from .providers import PushMessage

TEMPLATE = "rollcall_started_v1"


def rollcall_started(event_id: str, building_id: str, kind: EventKind) -> PushMessage:
    drill = kind == EventKind.DRILL
    return PushMessage(
        title="Tatbikat: yoklama başladı" if drill else "Yoklama başladı",
        body="Binanızda yoklama açıldı. Güvende misiniz? Durumunuzu uygulamadan bildirin.",
        data={"type": "rollcall_started", "template": TEMPLATE, "event_id": event_id,
              "building_id": building_id, "kind": kind.value},
    )
