"""Bina düzeyinde yetkilendirme: kim, hangi binanın hangi verisine erişebilir.

Rol (users.role) tek başına yetki vermez. Yetki, kullanıcının o BİNAYLA ilişkisinden doğar:

  manager      buildings.manager_user_id = kullanıcı          → yalnızca yönettiği bina
  resident     binadaki bir hanenin üyesi (ayrılmamış)         → yalnızca oturduğu bina
  rescue_team  rolü rescue_team VE binada aktif olay var       → olay sürerken, kayıtlı erişim

Bir kullanıcı aynı binada hem yönetici hem sakin olabilir; en geniş izin geçerlidir.
Ek adres (addresses) hiçbir ilişki oluşturmaz.

ACCESS_RULES her uç nokta grubunun kuralıdır; uç noktalar `authorize()` ya da
`building_permission()` bağımlılığıyla bu tabloyu kullanır. Tablonun okunur hâli: docs/auth.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.models import (
    AccessLog,
    Apartment,
    Building,
    Event,
    EventStatus,
    Household,
    HouseholdMember,
    HouseholdRole,
    UserRole,
)

from .deps import AuthContext, current_auth


class Relation(StrEnum):
    MANAGER = "manager"
    RESIDENT = "resident"
    RESCUE_TEAM = "rescue_team"


class View(StrEnum):
    """Verinin hangi süzgeçten geçirilerek döneceği."""

    FULL_ADMIN = "full_admin"              # bina yapısı, daire kodu durumu; kişi/oda/isim YOK
    REGISTRATION_ONLY = "registration_only"  # daire başına kayıtlı mı / kaç kişi
    RESIDENT = "resident"                  # kendi hanesi tam; komşular (aktif olayda) isimsiz
    TEAM = "team"                          # TeamPersonView: isim, telefon, sağlık ayrıntısı yok


class Action(StrEnum):
    BUILDING_VIEW = "building.view"              # ad, adres, katlar, daire numaraları
    BUILDING_EDIT = "building.edit"              # bina, kat, daire ekle/düzenle/sil
    JOIN_CODES_MANAGE = "join_codes.manage"      # daire kodu üret / yenile / iptal
    EVENT_MANAGE = "event.manage"                # olay / tatbikat başlat, kapat
    STATUS_VIEW = "status.view"                  # bina durum ekranı (yoklama özeti)
    CHECKIN_SUBMIT = "checkin.submit"            # yoklama bildirimi (kendisi / hanesi)
    NEIGHBOR_STATEMENT = "neighbor.statement"    # komşu beyanı (en fazla "muhtemelen güvende")
    TEAM_SUMMARY_VIEW = "team.summary"           # ekip öncelik özeti / devir
    INCIDENT_REPORT = "incident.report"          # olay bildirimi (hasar, çökme, ses...)
    INCIDENT_VIEW = "incident.view"              # binanın olay bildirimleri listesi
    INCIDENT_VERIFY = "incident.verify"          # olay bildirimini teyit et / reddet
    ACCESS_LOG_VIEW = "access_log.view"          # binanın erişim kaydı


@dataclass(frozen=True)
class Rule:
    allowed: dict[Relation, View]
    needs_active_event: frozenset[Relation] = frozenset()   # bu ilişkiler yalnızca olayda
    logged: frozenset[Relation] = frozenset()                # access_logs'a yazılır


_M, _R, _T = Relation.MANAGER, Relation.RESIDENT, Relation.RESCUE_TEAM

ACCESS_RULES: dict[Action, Rule] = {
    Action.BUILDING_VIEW: Rule(
        {_M: View.FULL_ADMIN, _R: View.REGISTRATION_ONLY, _T: View.TEAM},
        needs_active_event=frozenset({_T}), logged=frozenset({_T})),
    Action.BUILDING_EDIT: Rule({_M: View.FULL_ADMIN}),
    Action.JOIN_CODES_MANAGE: Rule({_M: View.FULL_ADMIN}, logged=frozenset({_M})),
    Action.EVENT_MANAGE: Rule({_M: View.FULL_ADMIN}, logged=frozenset({_M})),
    Action.STATUS_VIEW: Rule(
        {_R: View.RESIDENT, _M: View.REGISTRATION_ONLY, _T: View.TEAM},
        needs_active_event=frozenset({_T}), logged=frozenset({_T})),
    Action.CHECKIN_SUBMIT: Rule(
        {_R: View.RESIDENT, _T: View.TEAM},
        needs_active_event=frozenset({_R, _T}), logged=frozenset({_T})),
    Action.NEIGHBOR_STATEMENT: Rule({_R: View.RESIDENT}, needs_active_event=frozenset({_R})),
    Action.TEAM_SUMMARY_VIEW: Rule(
        {_T: View.TEAM}, needs_active_event=frozenset({_T}), logged=frozenset({_T})),
    Action.ACCESS_LOG_VIEW: Rule({_M: View.FULL_ADMIN}),
    # Binayla ilişkisi olmayan yakındaki kullanıcı da bildirebilir; o yol uç noktada ayrıca
    # (konum + mesafe + sıklık sınırı) denetlenir: app/api/incidents_v1.py
    Action.INCIDENT_REPORT: Rule(
        {_M: View.FULL_ADMIN, _R: View.RESIDENT, _T: View.TEAM},
        needs_active_event=frozenset({_T}), logged=frozenset({_T})),
    Action.INCIDENT_VIEW: Rule(
        {_M: View.FULL_ADMIN, _R: View.RESIDENT, _T: View.TEAM},
        needs_active_event=frozenset({_T}), logged=frozenset({_T})),
    Action.INCIDENT_VERIFY: Rule(
        {_T: View.TEAM}, needs_active_event=frozenset({_T}), logged=frozenset({_T})),
}

# Bina dışı, kişinin kendi verisi: yalnızca sahibi (rol fark etmez). Başkasınınkine erişim yok.
OWN_DATA_ONLY = ("addresses", "active_location", "consents", "auth.me")

NOT_FOUND = "Bina bulunamadı"
NO_ACCESS = "Bu binada bu işlem için yetkiniz yok."
TEAM_NEEDS_EVENT = "Ekip erişimi yalnızca binada aktif bir olay varken açılır."
EVENT_REQUIRED = "Bu işlem yalnızca aktif bir olay varken yapılabilir."


@dataclass(frozen=True)
class Grant:
    building: Building
    relation: Relation
    view: View
    event: Event | None


def active_event(s: Session, building_id: str) -> Event | None:
    return s.scalar(select(Event).where(Event.building_id == building_id,
                                        Event.status == EventStatus.ACTIVE))


def is_resident(s: Session, user_id: str, building_id: str) -> bool:
    return s.scalar(
        select(HouseholdMember.id)
        .join(Household, Household.id == HouseholdMember.household_id)
        .join(Apartment, Apartment.id == Household.apartment_id)
        .where(HouseholdMember.user_id == user_id, HouseholdMember.left_at.is_(None),
               Apartment.building_id == building_id)
        .limit(1)) is not None


def relations(s: Session, ctx: AuthContext, b: Building, ev: Event | None) -> set[Relation]:
    out: set[Relation] = set()
    if b.manager_user_id == ctx.user.id and ctx.role == UserRole.BUILDING_MANAGER:
        out.add(Relation.MANAGER)
    if is_resident(s, ctx.user.id, b.id):
        out.add(Relation.RESIDENT)
    if ctx.role == UserRole.RESCUE_TEAM:
        out.add(Relation.RESCUE_TEAM)
    return out


# Aynı kişi birden fazla ilişkiyle izinliyse hangisinin süzgeci kullanılır (geniş → dar)
_PREFERENCE = (Relation.MANAGER, Relation.RESIDENT, Relation.RESCUE_TEAM)


def authorize(s: Session, ctx: AuthContext, building_id: str, action: Action,
              now: datetime) -> Grant:
    """İzin verilirse Grant döner; yoksa 404 (bina yok) ya da 403. Ekip ve kayıtlı erişimler
    access_logs'a yazılır (çağıran commit eder)."""
    b = s.get(Building, building_id)
    if b is None:
        raise HTTPException(404, NOT_FOUND)
    rule = ACCESS_RULES[action]
    ev = active_event(s, b.id)
    have = relations(s, ctx, b, ev)
    candidates = [r for r in _PREFERENCE if r in have and r in rule.allowed]
    if not candidates:
        raise HTTPException(403, NO_ACCESS)
    usable = [r for r in candidates if r not in rule.needs_active_event or ev is not None]
    if not usable:
        raise HTTPException(403, TEAM_NEEDS_EVENT if candidates == [Relation.RESCUE_TEAM]
                            else EVENT_REQUIRED)
    rel = usable[0]
    if rel in rule.logged:
        s.add(AccessLog(user_id=ctx.user.id, building_id=b.id, role=rel.value,
                        action=action.value, created_at=now, updated_at=now))
        s.flush()
    return Grant(b, rel, rule.allowed[rel], ev)


def building_permission(action: Action) -> Callable[..., Grant]:
    """Yol parametresi `building_id` olan uç noktalar için bağımlılık:
        def uc(building_id: str, grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)))
    """
    from .deps import auth_now

    def dep(building_id: str, ctx: AuthContext = Depends(current_auth),
            s: Session = Depends(get_db)) -> Grant:
        grant = authorize(s, ctx, building_id, action, auth_now())
        s.commit()   # erişim kaydı, uç nokta hata verse de kalsın
        return grant

    return dep


# --- Hane düzeyi -------------------------------------------------------------------

def household_membership(s: Session, user_id: str, household_id: str) -> HouseholdMember | None:
    return s.scalar(select(HouseholdMember).where(
        HouseholdMember.household_id == household_id, HouseholdMember.user_id == user_id,
        HouseholdMember.left_at.is_(None)))


def require_household_member(s: Session, ctx: AuthContext, household_id: str) -> HouseholdMember:
    """Hanenin kendi verisi (isimler dahil) yalnızca o hanenin üyelerine açıktır. Bina yöneticisi
    ve ekip bu yoldan hane verisine erişemez."""
    m = household_membership(s, ctx.user.id, household_id)
    if m is None:
        raise HTTPException(403, "Bu hanenin üyesi değilsiniz.")
    return m


def require_household_manager(s: Session, ctx: AuthContext, household_id: str) -> HouseholdMember:
    """Hane üyesi ekleme/çıkarma, hesapsız (dependent) üye adına bilgi ve onay: yalnızca hane
    yöneticisi (yetkili hane hesabı)."""
    m = require_household_member(s, ctx, household_id)
    if m.role != HouseholdRole.MANAGER:
        raise HTTPException(403, "Bu işlem yalnızca hane yöneticisi içindir.")
    return m
