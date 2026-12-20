"""Dış sağlayıcı sınırı: deprem verisi akışı ve push bildirimi.

Durum:
- Deprem akışı: yalnızca `none` (bağlı değil). AFAD / Kandilli istemcisi yazılmadı.
- Push:
  - `none` (varsayılan): yapılandırılmamış, hiçbir şey gönderilmez.
  - `log`: yalnızca geliştirmede; mesaj konsola yazılır, telefona GİTMEZ (`dev_logged`).
  - `fcm`: Firebase Cloud Messaging HTTP v1 (app/alerts/fcm.py). Servis hesabı anahtarı
    (BK_FCM_CREDENTIALS_FILE) olmadan sunucu başlamaz. Anahtar repoya girmez.

Gerçek bir sağlayıcı eklemek için bu dosyadaki Protocol'lerden birini uygulayan sınıf yazılır,
`QUAKE_FEEDS` / `PUSH_PROVIDERS` tablosuna eklenir ve gereksinimler docs/architecture.md'deki
"Dış sağlayıcılar" bölümüne göre karşılanır. Tablolarda olmayan ad sunucu açılırken reddedilir;
böylece yapılandırılmamış bir sağlayıcı bağlıymış gibi görünemez.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from app.models.enums import DispatchStatus

if TYPE_CHECKING:
    from app.core.settings import Settings

log = logging.getLogger("bina_karti.alerts")


class ProviderNotConfigured(RuntimeError):
    """Sağlayıcı yapılandırılmamış; çağıran bunu 'bağlı değil' olarak göstermelidir."""


# --- deprem verisi akışı ---------------------------------------------------------------

@dataclass(frozen=True)
class QuakeReport:
    """Resmî akıştan gelecek tek bir deprem kaydı (henüz hiçbir akış bunu üretmiyor)."""

    provider: str          # örn. "afad"
    external_id: str       # sağlayıcının deprem kimliği → events.external_ref (yineleme kontrolü)
    magnitude: float
    latitude: float
    longitude: float
    depth_km: float | None
    occurred_at: datetime  # UTC


class QuakeFeed(Protocol):
    name: str
    configured: bool

    def fetch_recent(self, since: datetime) -> list[QuakeReport]:
        """`since` sonrası depremleri döner. Ağ hatasında istisna fırlatır."""
        ...


class NotConfiguredQuakeFeed:
    name = "none"
    configured = False

    def fetch_recent(self, since: datetime) -> list[QuakeReport]:
        raise ProviderNotConfigured("Deprem verisi akışı bağlı değil (BK_QUAKE_FEED=none).")


# --- push bildirimi ------------------------------------------------------------------

@dataclass(frozen=True)
class PushMessage:
    """Telefona gidecek içerik. Kişisel veri İÇERMEZ (bkz. app/alerts/messages.py)."""

    title: str
    body: str
    data: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PushResult:
    status: DispatchStatus
    delivered: int = 0
    failed: int = 0
    error: str | None = None   # kısa, kişisel veri ve belirteç içermeyen açıklama
    # Sağlayıcının "bu belirteç artık geçersiz" dediği belirteçler; servis devre dışı bırakır
    invalid_tokens: tuple[str, ...] = ()


class PushProvider(Protocol):
    name: str
    configured: bool

    def send(self, tokens: list[str], message: PushMessage) -> PushResult:
        """Cihaz belirteçlerine gönderir. Ağ / sağlayıcı hatasında istisna fırlatabilir;
        çağıran yakalar ve `failed` olarak kaydeder."""
        ...


class NotConfiguredPush:
    name = "none"
    configured = False

    def send(self, tokens: list[str], message: PushMessage) -> PushResult:
        return PushResult(DispatchStatus.NOT_CONFIGURED, failed=0,
                          error="Push sağlayıcısı yapılandırılmamış; bildirim gönderilmedi.")


class DevLogPush:
    """Yalnızca geliştirme: mesajı konsola yazar. Belirteçler yazılmaz, yalnızca sayısı."""

    name = "log"
    configured = False   # gerçek gönderim değil

    def send(self, tokens: list[str], message: PushMessage) -> PushResult:
        log.warning("[GELİŞTİRME / gönderilmedi] push %d cihaz: %s — %s %s",
                    len(tokens), message.title, message.body, message.data)
        return PushResult(DispatchStatus.DEV_LOGGED)


def _fcm(settings: "Settings") -> PushProvider:
    from .fcm import FcmPush

    return FcmPush.from_settings(settings)


QUAKE_FEEDS: dict[str, type] = {"none": NotConfiguredQuakeFeed}
PUSH_PROVIDERS: dict[str, object] = {"none": NotConfiguredPush, "log": DevLogPush, "fcm": _fcm}
PLANNED = {"afad", "kandilli"}   # adı bilinen ama uygulanmamış sağlayıcılar


def _check(kind: str, value: str, table: dict[str, object]) -> None:
    if value in table:
        return
    if value in PLANNED:
        raise ValueError(f"{kind}={value}: bu entegrasyon henüz uygulanmadı "
                         f"(bkz. docs/architecture.md, 'Dış sağlayıcılar').")
    raise ValueError(f"{kind} şunlardan biri olmalı: {', '.join(table)}")


def check_provider_settings(settings: "Settings") -> None:
    from app.core.settings import InsecureSettings

    try:
        _check("BK_PUSH_PROVIDER", settings.push_provider, PUSH_PROVIDERS)
        _check("BK_QUAKE_FEED", settings.quake_feed, QUAKE_FEEDS)
    except ValueError as e:
        raise InsecureSettings(str(e)) from None
    if settings.push_provider == "log" and settings.env != "development":
        if settings.env == "production":
            return   # validate() üretim sorunları listesinde ayrıca bildirir
        raise InsecureSettings("BK_PUSH_PROVIDER=log yalnızca BK_ENV=development iken kullanılır")
    if settings.push_provider == "fcm":
        from .fcm import load_service_account

        try:
            load_service_account(settings.fcm_credentials_file)
        except ValueError as e:
            raise InsecureSettings(str(e)) from None


def build_push(settings: "Settings") -> PushProvider:
    factory = PUSH_PROVIDERS[settings.push_provider]
    return factory(settings) if factory is _fcm else factory()


def build_quake_feed(settings: "Settings") -> QuakeFeed:
    return QUAKE_FEEDS[settings.quake_feed]()
