"""Yeni veri modelinin enum değerleri. Veritabanında metin + CHECK kısıtı olarak saklanır."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    RESIDENT = "resident"                  # bina sakini (şifresiz, cihaz anahtarıyla)
    BUILDING_MANAGER = "building_manager"  # bina yöneticisi
    RESCUE_TEAM = "rescue_team"            # arama kurtarma ekibi


class AuthMethod(StrEnum):
    DEVICE_KEY = "device_key"   # sakin: şifresiz, sunucunun verdiği cihaz anahtarı
    EMAIL_LINK = "email_link"   # e-posta bağlantısı (ileride; şu an kullanılmıyor)
    PASSWORD = "password"       # yönetici / ekip: e-posta + şifre (scrypt özeti)


class SessionKind(StrEnum):
    DEVICE = "device"       # sakin cihazı
    PASSWORD = "password"   # e-posta + şifre girişi
    DEV = "dev"             # yalnızca geliştirme ortamındaki demo girişi


class BuildingStatus(StrEnum):
    DRAFT = "draft"
    VERIFIED = "verified"
    ARCHIVED = "archived"


class Facade(StrEnum):
    NORTH = "north"
    EAST = "east"
    SOUTH = "south"
    WEST = "west"


class WindowView(StrEnum):
    STREET = "street"        # yola bakan
    GARDEN = "garden"        # bahçeye bakan
    COURTYARD = "courtyard"  # iç avluya bakan
    OTHER = "other"


class HouseholdRole(StrEnum):
    MANAGER = "manager"      # yetkili hane hesabı
    MEMBER = "member"        # kendi hesabı olan üye
    DEPENDENT = "dependent"  # hesabı olmayan üye (bebek, çocuk, telefonsuz); yönetici bildirir


class AgeGroup(StrEnum):
    ADULT = "adult"
    CHILD = "child"
    BABY = "baby"
    ELDERLY = "elderly"


class AddressKind(StrEnum):
    HOME = "home"
    WORK = "work"
    SCHOOL = "school"
    FAMILY = "family"
    OTHER = "other"


class LocationMode(StrEnum):
    HOME = "home"                    # kayıtlı olduğu hanede
    SAVED_ADDRESS = "saved_address"  # ek adreslerinden birinde
    AWAY = "away"                    # uzakta
    UNKNOWN = "unknown"


class ConsentKind(StrEnum):
    PRIVACY_NOTICE = "privacy_notice"          # aydınlatma metni okundu
    HEALTH_DATA = "health_data"                # sağlık bilgisi (yatalak, oksijen...)
    LOCATION = "location"                      # konum sinyalleri
    CONTACT_SHARING = "contact_sharing"        # iletişim bilgisinin ekiple paylaşılması
    PUSH_NOTIFICATIONS = "push_notifications"


class EventKind(StrEnum):
    EARTHQUAKE = "earthquake"
    DRILL = "drill"


class TriggerSource(StrEnum):
    """Olayın nasıl başladığı. Gerçek deprem kaynağı henüz bağlı değildir: OFFICIAL_FEED
    yalnızca ileride bağlanınca kullanılır; demoda SIMULATED_OFFICIAL yazılır."""

    MANUAL = "manual"
    DEVICE_SHAKE = "device_shake"
    DAMAGE_REPORTS = "damage_reports"
    SIMULATED_OFFICIAL = "simulated_official"
    OFFICIAL_FEED = "official_feed"


class EventStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


class ReporterRole(StrEnum):
    SELF = "self"                # kişi kendisi
    HOUSEHOLD = "household"      # aynı haneden
    NEIGHBOR = "neighbor"        # aynı binadan komşu
    RESCUE_TEAM = "rescue_team"
    OUTSIDE = "outside"          # bina dışından


class ReportedStatus(StrEnum):
    """Bildirimde söylenen durum. "Yanıt yok" burada yoktur: kayıt gelmemesi demektir ve
    tehlike ya da enkaz altında olma anlamına gelmez."""

    SAFE = "safe"                    # yalnızca kendisi, hane ya da ekip söyleyebilir
    PROBABLY_SAFE = "probably_safe"  # komşu / dışarıdan görüldü (komşu beyanı)
    NEEDS_HELP = "needs_help"
    NOT_IN_BUILDING = "not_in_building"
