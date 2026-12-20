"""Sakin tarafı (/v1): daire koduyla katılma, hane üyeleri, ek adresler ve aktif konum.

İki ayrı kavram, iki ayrı yol:
- Bina katılımı (sakinlik): YALNIZCA daire koduyla /v1/join → household_members kaydı.
- Ek adres: /v1/me/addresses → addresses kaydı. Bir binaya bağlansa bile kişiyi o binanın
  sakini yapmaz ve o binanın hiçbir verisine erişim vermez.

Yetki: hane verisi yalnızca o hanenin aktif üyelerine açıktır; üye ekleme/çıkarma hane
yöneticisinin işidir (kişi kendi kaydını düzenleyebilir ve haneden ayrılabilir). Adres ve
konum yalnızca sahibine aittir; başkasınınki 404 döner (var olup olmadığı da söylenmez).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext, auth_now, current_auth
from app.auth.policy import require_household_manager, require_household_member
from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.db.join_codes import hash_join_code
from app.models import (
    ActiveLocation,
    Address,
    Apartment,
    Building,
    Floor,
    Household,
    HouseholdMember,
    HouseholdRole,
    LocationMode,
)
from app.schemas import v1 as sc

router = APIRouter(prefix="/v1", tags=["sakin (v1)"])

MAX_MEMBERS = 20
BAD_CODE = "Kod geçersiz ya da süresi dolmuş."
TOO_MANY = "Çok fazla hatalı kod denemesi. 15 dakika sonra yeniden deneyin."


# --- yardımcılar ---------------------------------------------------------------------

def _active_members(s: Session, household_id: str) -> list[HouseholdMember]:
    return list(s.scalars(select(HouseholdMember).where(
        HouseholdMember.household_id == household_id, HouseholdMember.left_at.is_(None))
        .order_by(HouseholdMember.created_at)))


def my_household_out(s: Session, m: HouseholdMember) -> sc.MyHouseholdOut:
    hh = s.get(Household, m.household_id)
    a = s.get(Apartment, hh.apartment_id)
    f = s.get(Floor, a.floor_id)
    b = s.get(Building, a.building_id)
    return sc.MyHouseholdOut(
        household_id=hh.id, my_member_id=m.id, my_role=m.role.value,
        building=sc.BuildingRef(id=b.id, name=b.name, address=sc.AddressOut(
            province=b.province, district=b.district, neighborhood=b.neighborhood,
            street=b.street, door_no=b.door_no)),
        apartment=sc.ApartmentRef(id=a.id, apartment_number=a.apartment_number,
                                  floor_number=f.floor_number, floor_label=f.label),
        member_count=len(_active_members(s, hh.id)))


def _member_out(m: HouseholdMember, me: HouseholdMember) -> sc.MemberOut:
    return sc.MemberOut(id=m.id, display_name=m.display_name, role=m.role.value,
                        age_group=m.age_group, has_phone=m.has_phone,
                        has_account=m.user_id is not None, is_me=m.id == me.id,
                        managed_by_member_id=m.managed_by_member_id, usual_facade=m.usual_facade)


def _target(s: Session, household_id: str, member_id: str) -> HouseholdMember:
    t = s.get(HouseholdMember, member_id)
    if t is None or t.household_id != household_id or t.left_at is not None:
        raise HTTPException(404, "Üye bulunamadı")
    return t


def _other_managers(members: list[HouseholdMember], exclude_id: str) -> list[HouseholdMember]:
    return [m for m in members if m.role == HouseholdRole.MANAGER and m.id != exclude_id]


# --- daire koduyla katılma -----------------------------------------------------------

@router.post("/join", status_code=201, response_model=sc.MyHouseholdOut,
             summary="Daire koduyla haneye katıl (sakinlik yalnızca böyle oluşur)")
def join(data: sc.JoinIn, request: Request, ctx: AuthContext = Depends(current_auth),
         s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    limiter = request.app.state.join_limiter
    ip = request.client.host if request.client else None
    if limiter.blocked(ctx.user.id, ip):
        raise HTTPException(429, TOO_MANY)
    now = auth_now()
    try:
        h = hash_join_code(data.code, settings.secret_key)
    except ValueError:
        limiter.failed(ctx.user.id, ip)
        raise HTTPException(404, BAD_CODE) from None
    a = s.scalar(select(Apartment).where(Apartment.join_code_hash == h,
                                         Apartment.join_code_expires_at > now))
    if a is None:
        limiter.failed(ctx.user.id, ip)
        raise HTTPException(404, BAD_CODE)

    hh = s.scalar(select(Household).where(Household.apartment_id == a.id)
                  .order_by(Household.created_at).limit(1))
    if hh is None:
        hh = Household(apartment_id=a.id, created_at=now, updated_at=now)
        s.add(hh)
        s.flush()
    active = _active_members(s, hh.id)
    if any(m.user_id == ctx.user.id for m in active):
        raise HTTPException(409, "Zaten bu hanenin üyesisiniz.")
    if len(active) >= MAX_MEMBERS:
        raise HTTPException(409, "Hane üye sınırına ulaştı.")
    # Hanede aktif yönetici yoksa katılan kişi hane yöneticisi olur
    role = HouseholdRole.MEMBER if _other_managers(active, "") else HouseholdRole.MANAGER
    m = s.scalar(select(HouseholdMember).where(HouseholdMember.household_id == hh.id,
                                               HouseholdMember.user_id == ctx.user.id))
    if m is None:   # daha önce ayrıldıysa aynı kayıt yeniden etkinleşir
        m = HouseholdMember(household_id=hh.id, user_id=ctx.user.id, created_at=now)
        s.add(m)
    m.role, m.display_name, m.age_group = role, data.display_name, data.age_group
    m.has_phone, m.left_at, m.updated_at = True, None, now
    s.commit()
    return my_household_out(s, m)


@router.get("/me/households", response_model=list[sc.MyHouseholdOut],
            summary="Üyesi olduğum haneler (oturduğum daireler)")
def my_households(ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    ms = s.scalars(select(HouseholdMember).where(HouseholdMember.user_id == ctx.user.id,
                                                 HouseholdMember.left_at.is_(None))
                   .order_by(HouseholdMember.created_at))
    return [my_household_out(s, m) for m in ms]


# --- hane üyeleri --------------------------------------------------------------------

@router.get("/households/{household_id}/members", response_model=list[sc.MemberOut],
            summary="Hane üyeleri (yalnızca aynı hanenin üyelerine)")
def list_members(household_id: str, ctx: AuthContext = Depends(current_auth),
                 s: Session = Depends(get_db)):
    me = require_household_member(s, ctx, household_id)
    return [_member_out(m, me) for m in _active_members(s, household_id)]


@router.post("/households/{household_id}/members", status_code=201, response_model=sc.MemberOut,
             summary="Hane yöneticisi: hesapsız üye ekle (bebek, çocuk, telefonsuz)")
def add_member(household_id: str, data: sc.MemberCreate, ctx: AuthContext = Depends(current_auth),
               s: Session = Depends(get_db)):
    me = require_household_manager(s, ctx, household_id)
    if len(_active_members(s, household_id)) >= MAX_MEMBERS:
        raise HTTPException(409, "Hane üye sınırına ulaştı.")
    now = auth_now()
    m = HouseholdMember(household_id=household_id, user_id=None, role=HouseholdRole.DEPENDENT,
                        display_name=data.display_name, age_group=data.age_group,
                        has_phone=data.has_phone, usual_facade=data.usual_facade,
                        managed_by_member_id=me.id, created_at=now, updated_at=now)
    s.add(m)
    s.commit()
    return _member_out(m, me)


@router.patch("/households/{household_id}/members/{member_id}", response_model=sc.MemberOut,
              summary="Üyeyi düzenle (yönetici: herkes; üye: yalnızca kendisi)")
def update_member(household_id: str, member_id: str, data: sc.MemberUpdate,
                  ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    me = require_household_member(s, ctx, household_id)
    t = _target(s, household_id, member_id)
    is_manager = me.role == HouseholdRole.MANAGER
    if not is_manager and t.id != me.id:
        raise HTTPException(403, "Yalnızca kendi bilginizi düzenleyebilirsiniz.")
    changes = data.model_dump(exclude_unset=True)
    if "role" in changes:
        if not is_manager:
            raise HTTPException(403, "Rolü yalnızca hane yöneticisi değiştirebilir.")
        if t.user_id is None:
            raise HTTPException(422, "Hesapsız üyenin rolü değiştirilemez.")
        if (changes["role"] == "member" and t.role == HouseholdRole.MANAGER
                and not _other_managers(_active_members(s, household_id), t.id)):
            raise HTTPException(409, "Hanede en az bir yönetici kalmalı.")
        changes["role"] = HouseholdRole(changes["role"])
    for k, v in changes.items():
        setattr(t, k, v)
    t.updated_at = auth_now()
    s.commit()
    return _member_out(t, me)


@router.delete("/households/{household_id}/members/{member_id}", status_code=204,
               summary="Üyeyi çıkar (yönetici) ya da haneden ayrıl (kendisi)")
def remove_member(household_id: str, member_id: str, ctx: AuthContext = Depends(current_auth),
                  s: Session = Depends(get_db)):
    me = require_household_member(s, ctx, household_id)
    t = _target(s, household_id, member_id)
    if me.role != HouseholdRole.MANAGER and t.id != me.id:
        raise HTTPException(403, "Yalnızca hane yöneticisi başka bir üyeyi çıkarabilir.")
    members = _active_members(s, household_id)
    now = auth_now()
    if t.role == HouseholdRole.MANAGER:
        others = _other_managers(members, t.id)
        if not others and any(m.id != t.id for m in members):
            raise HTTPException(409, "Hanede başka üyeler var; önce birini hane yöneticisi yapın.")
        for m in members:   # hesapsız üyeler başka bir yöneticiye geçer
            if m.managed_by_member_id == t.id and others:
                m.managed_by_member_id = others[0].id
    # Kayıt silinmez, ayrıldı olarak işaretlenir (geçmiş yoklama kayıtları tutarlı kalsın)
    t.left_at, t.updated_at = now, now
    s.commit()
    return Response(status_code=204)


# --- ek adres ------------------------------------------------------------------------

def _own_address(s: Session, ctx: AuthContext, address_id: str) -> Address:
    a = s.get(Address, address_id)
    if a is None or a.user_id != ctx.user.id:
        raise HTTPException(404, "Adres bulunamadı")
    return a


def _check_building(s: Session, building_id: str | None) -> None:
    if building_id is not None and s.get(Building, building_id) is None:
        raise HTTPException(422, "Bağlanmak istenen bina bulunamadı.")


def _save(s: Session) -> None:
    try:
        s.commit()
    except IntegrityError as e:
        s.rollback()
        raise HTTPException(409, "Bu etiketle bir adresiniz zaten var.") from e


@router.get("/me/addresses", response_model=list[sc.SavedAddressOut], summary="Ek adreslerim")
def list_addresses(ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    return list(s.scalars(select(Address).where(Address.user_id == ctx.user.id)
                          .order_by(Address.created_at)))


@router.post("/me/addresses", status_code=201, response_model=sc.SavedAddressOut,
             summary="Ek adres ekle (iş, okul, aile evi...) — bina sakinliği oluşturmaz")
def add_address(data: sc.SavedAddressIn, ctx: AuthContext = Depends(current_auth),
                s: Session = Depends(get_db)):
    count = s.scalar(select(func.count(Address.id)).where(Address.user_id == ctx.user.id)) or 0
    if count >= sc.MAX_ADDRESSES:
        raise HTTPException(409, f"En çok {sc.MAX_ADDRESSES} ek adres kaydedilebilir.")
    _check_building(s, data.building_id)
    now = auth_now()
    a = Address(user_id=ctx.user.id, created_at=now, updated_at=now, **data.model_dump())
    s.add(a)
    _save(s)
    return a


@router.patch("/me/addresses/{address_id}", response_model=sc.SavedAddressOut,
              summary="Ek adresi düzenle")
def update_address(address_id: str, data: sc.SavedAddressUpdate,
                   ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    a = _own_address(s, ctx, address_id)
    changes = data.model_dump(exclude_unset=True)
    if "building_id" in changes:
        _check_building(s, changes["building_id"])
    for k, v in changes.items():
        setattr(a, k, v)
    a.updated_at = auth_now()
    _save(s)
    return a


@router.delete("/me/addresses/{address_id}", status_code=204, summary="Ek adresi sil")
def delete_address(address_id: str, ctx: AuthContext = Depends(current_auth),
                   s: Session = Depends(get_db)):
    a = _own_address(s, ctx, address_id)
    loc = s.get(ActiveLocation, ctx.user.id)
    if loc is not None and loc.address_id == a.id:   # seçili adres silinirse konum "bilinmiyor"
        s.delete(loc)
    s.delete(a)
    s.commit()
    return Response(status_code=204)


# --- aktif konum (seçim) -------------------------------------------------------------

def _location_out(loc: ActiveLocation | None) -> sc.LocationOut:
    if loc is None:
        return sc.LocationOut(mode=LocationMode.UNKNOWN)
    return sc.LocationOut.model_validate(loc)


@router.get("/me/location", response_model=sc.LocationOut, summary="Şu an seçili konumum")
def get_location(ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    return _location_out(s.get(ActiveLocation, ctx.user.id))


@router.put("/me/location", response_model=sc.LocationOut,
            summary="Konum seç: evim (hane) / ek adresim / uzakta / bilinmiyor")
def set_location(data: sc.LocationIn, ctx: AuthContext = Depends(current_auth),
                 s: Session = Depends(get_db)):
    now = auth_now()
    if data.mode == LocationMode.HOME:
        require_household_member(s, ctx, data.household_id)
    if data.mode == LocationMode.SAVED_ADDRESS:
        _own_address(s, ctx, data.address_id)
    if data.valid_until is not None and _aware(data.valid_until) <= now:
        raise HTTPException(422, "Bitiş zamanı gelecekte olmalı.")
    loc = s.get(ActiveLocation, ctx.user.id)
    if loc is None:
        loc = ActiveLocation(user_id=ctx.user.id, created_at=now)
        s.add(loc)
    loc.mode, loc.household_id, loc.address_id = data.mode, data.household_id, data.address_id
    loc.valid_until = data.valid_until
    loc.selected_at = loc.updated_at = now
    s.commit()
    return _location_out(loc)


def _aware(dt: datetime) -> datetime:
    from app.core.clock import as_utc

    return as_utc(dt)
