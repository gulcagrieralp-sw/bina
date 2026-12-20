"""Bina, kat, daire ve daire katılım kodu (/v1). Yalnızca yeni veri modeli.

Yetki: app/auth/policy.py. Bina oluşturan kişi o binanın yöneticisi olur; düzenleme ve kod
işlemleri yalnızca yöneticinin kendi binasında yapılabilir (başka bina → 403, olmayan → 404).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import AuthContext, auth_now, require_roles
from app.auth.policy import Action, Grant, Relation, View, building_permission
from app.core.codes import address_key, new_invite_code
from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.db.join_codes import hash_join_code
from app.models import (
    Apartment,
    Building,
    BuildingStatus,
    Floor,
    Household,
    HouseholdMember,
    UserRole,
)
from app.schemas import v1 as sc

router = APIRouter(prefix="/v1", tags=["bina (v1)"])

manager_only = require_roles(UserRole.BUILDING_MANAGER)


# --- yardımcılar ---------------------------------------------------------------------

def registered_apartment_ids(s: Session, building_id: str) -> set[str]:
    """Aktif (ayrılmamış) en az bir üyesi olan hanenin bulunduğu daireler."""
    rows = s.scalars(
        select(Household.apartment_id).distinct()
        .join(HouseholdMember, HouseholdMember.household_id == Household.id)
        .join(Apartment, Apartment.id == Household.apartment_id)
        .where(Apartment.building_id == building_id, HouseholdMember.left_at.is_(None)))
    return set(rows)


def _address(b: Building) -> sc.AddressOut:
    return sc.AddressOut(province=b.province, district=b.district, neighborhood=b.neighborhood,
                         street=b.street, door_no=b.door_no)


def _code_status(a: Apartment, now: datetime) -> sc.JoinCodeStatus:
    active = (a.join_code_hash is not None and a.join_code_expires_at is not None
              and a.join_code_expires_at > now)
    return sc.JoinCodeStatus(active=active, created_at=a.join_code_created_at if active else None,
                             expires_at=a.join_code_expires_at if active else None)


def _apartment_out(a: Apartment, floor: Floor, view: View, registered: set[str],
                   now: datetime) -> sc.ApartmentOut:
    out = sc.ApartmentOut(id=a.id, apartment_number=a.apartment_number, floor_id=floor.id,
                          floor_number=floor.floor_number, position=a.position, facade=a.facade,
                          window_view=a.window_view)
    if view in (View.FULL_ADMIN, View.REGISTRATION_ONLY):
        out.registered = a.id in registered
    if view == View.FULL_ADMIN:
        out.join_code = _code_status(a, now)
    return out


def building_out(s: Session, b: Building, grant_view: View, relation: Relation,
                 now: datetime) -> sc.BuildingOut:
    registered = registered_apartment_ids(s, b.id)
    floors = [sc.FloorOut(id=f.id, floor_number=f.floor_number, label=f.label,
                          apartments=[_apartment_out(a, f, grant_view, registered, now)
                                      for a in f.apartments])
              for f in b.floors]
    return sc.BuildingOut(
        id=b.id, name=b.name, address=_address(b), latitude=b.latitude, longitude=b.longitude,
        status=b.status, floor_count=len(floors),
        apartment_count=sum(len(f.apartments) for f in floors),
        your_relation=relation.value, floors=floors)


def _floor_in(b: Building, floor_id: str, s: Session) -> Floor:
    f = s.get(Floor, floor_id)
    if f is None or f.building_id != b.id:
        raise HTTPException(404, "Kat bulunamadı")
    return f


def _apartment_in(b: Building, apartment_id: str, s: Session) -> Apartment:
    a = s.get(Apartment, apartment_id)
    if a is None or a.building_id != b.id:
        raise HTTPException(404, "Daire bulunamadı")
    return a


def _used_numbers(s: Session, building_id: str) -> set[str]:
    return set(s.scalars(select(Apartment.apartment_number)
                         .where(Apartment.building_id == building_id)))


def _next_numbers(used: set[str], count: int) -> list[str]:
    out, n = [], 1
    while len(out) < count:
        if str(n) not in used:
            out.append(str(n))
            used.add(str(n))
        n += 1
    return out


def _add_floor(s: Session, b: Building, fin: sc.FloorIn, used: set[str], now: datetime) -> Floor:
    f = Floor(building_id=b.id, floor_number=fin.floor_number, label=fin.label,
              created_at=now, updated_at=now)
    s.add(f)
    s.flush()
    if fin.apartment_numbers is not None:
        clash = used & set(fin.apartment_numbers)
        if clash:
            raise HTTPException(409, f"Bu daire numarası binada zaten var: {sorted(clash)[0]}")
        numbers = fin.apartment_numbers
        used.update(numbers)
    else:
        numbers = _next_numbers(used, fin.apartment_count)
    for pos, no in enumerate(numbers, start=1):
        s.add(Apartment(building_id=b.id, floor_id=f.id, apartment_number=no, position=pos,
                        created_at=now, updated_at=now))
    s.flush()
    return f


def _commit(s: Session, conflict: str) -> None:
    try:
        s.commit()
    except IntegrityError as e:
        s.rollback()
        raise HTTPException(409, conflict) from e


def _reload(s: Session, b: Building) -> Building:
    s.expire_all()
    return s.get(Building, b.id)


# --- bina ----------------------------------------------------------------------------

@router.post("/buildings", status_code=201, response_model=sc.BuildingOut,
             summary="Yönetici: bina oluştur (kat başına ayrı daire sayısı)")
def create_building(data: sc.BuildingCreate, ctx: AuthContext = Depends(manager_only),
                    s: Session = Depends(get_db)):
    now = auth_now()
    key = address_key(data.province, data.district, data.neighborhood, data.street, data.door_no)
    if s.scalar(select(Building.id).where(Building.address_key == key,
                                          Building.status == BuildingStatus.VERIFIED)):
        raise HTTPException(409, "Bu adreste doğrulanmış bir bina zaten kayıtlı.")
    b = Building(name=data.name, province=data.province, district=data.district,
                 neighborhood=data.neighborhood, street=data.street, door_no=data.door_no,
                 address_key=key, latitude=data.latitude, longitude=data.longitude,
                 manager_user_id=ctx.user.id, created_at=now, updated_at=now)
    s.add(b)
    s.flush()
    explicit = {n for f in data.floors for n in (f.apartment_numbers or [])}
    used = set(explicit)
    # Önce numarası verilen katlar, sonra otomatik numaralananlar (çakışma olmasın)
    for fin in sorted(data.floors, key=lambda f: (f.apartment_numbers is None, f.floor_number)):
        if fin.apartment_numbers is not None:
            used -= set(fin.apartment_numbers)
        _add_floor(s, b, fin, used, now)
    _commit(s, "Bina kaydedilemedi: kat ya da daire numarası çakışıyor.")
    return building_out(s, _reload(s, b), View.FULL_ADMIN, Relation.MANAGER, now)


@router.get("/buildings/mine", response_model=list[sc.BuildingSummary],
            summary="Yönetici: yönettiğim binalar")
def my_buildings(ctx: AuthContext = Depends(manager_only), s: Session = Depends(get_db)):
    out = []
    for b in s.scalars(select(Building).where(Building.manager_user_id == ctx.user.id)
                       .order_by(Building.created_at)):
        apts = s.scalar(select(func.count(Apartment.id)).where(Apartment.building_id == b.id))
        out.append(sc.BuildingSummary(
            id=b.id, name=b.name, address=_address(b), status=b.status,
            floor_count=len(b.floors), apartment_count=apts or 0,
            registered_apartment_count=len(registered_apartment_ids(s, b.id))))
    return out


@router.get("/buildings/{building_id}", response_model=sc.BuildingOut,
            response_model_exclude_none=True,
            summary="Bina ayrıntısı (görünüm role göre süzülür)")
def get_building(building_id: str, grant: Grant = Depends(building_permission(Action.BUILDING_VIEW)),
                 s: Session = Depends(get_db)):
    return building_out(s, grant.building, grant.view, grant.relation, auth_now())


@router.patch("/buildings/{building_id}", response_model=sc.BuildingOut,
              summary="Yönetici: bina adını / adresini düzenle")
def update_building(building_id: str, data: sc.BuildingUpdate,
                    grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                    s: Session = Depends(get_db)):
    now = auth_now()
    b = grant.building
    changes = data.model_dump(exclude_unset=True)
    for k, v in changes.items():
        if v is None and k not in ("latitude", "longitude"):
            raise HTTPException(422, f"{k} boş olamaz")
        setattr(b, k, v)
    if changes.keys() & {"province", "district", "neighborhood", "street", "door_no"}:
        if b.status == BuildingStatus.VERIFIED:
            raise HTTPException(409, "Doğrulanmış binanın adresi değiştirilemez.")
        b.address_key = address_key(b.province, b.district, b.neighborhood, b.street, b.door_no)
    b.updated_at = now
    _commit(s, "Bina güncellenemedi.")
    return building_out(s, _reload(s, b), View.FULL_ADMIN, Relation.MANAGER, now)


# --- kat -----------------------------------------------------------------------------

@router.post("/buildings/{building_id}/floors", status_code=201, response_model=sc.FloorOut,
             summary="Yönetici: kat ekle (daire sayısıyla)")
def add_floor(building_id: str, data: sc.FloorCreate,
              grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
              s: Session = Depends(get_db)):
    now = auth_now()
    b = grant.building
    if s.scalar(select(Floor.id).where(Floor.building_id == b.id,
                                       Floor.floor_number == data.floor_number)):
        raise HTTPException(409, "Bu kat numarası binada zaten var.")
    total = s.scalar(select(func.count(Apartment.id)).where(Apartment.building_id == b.id)) or 0
    if total + data.apartment_count > sc.MAX_APARTMENTS:
        raise HTTPException(422, f"Bir binada en çok {sc.MAX_APARTMENTS} daire olabilir.")
    f = _add_floor(s, b, data, _used_numbers(s, b.id), now)
    _commit(s, "Kat eklenemedi: numara çakışıyor.")
    s.refresh(f)
    return sc.FloorOut(id=f.id, floor_number=f.floor_number, label=f.label,
                       apartments=[_apartment_out(a, f, View.FULL_ADMIN, set(), now)
                                   for a in f.apartments])


@router.patch("/buildings/{building_id}/floors/{floor_id}", response_model=sc.FloorOut,
              summary="Yönetici: kat etiketini değiştir")
def update_floor(building_id: str, floor_id: str, data: sc.FloorUpdate,
                 grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                 s: Session = Depends(get_db)):
    now = auth_now()
    f = _floor_in(grant.building, floor_id, s)
    f.label, f.updated_at = data.label, now
    _commit(s, "Kat güncellenemedi.")
    reg = registered_apartment_ids(s, grant.building.id)
    return sc.FloorOut(id=f.id, floor_number=f.floor_number, label=f.label,
                       apartments=[_apartment_out(a, f, View.FULL_ADMIN, reg, now)
                                   for a in f.apartments])


@router.delete("/buildings/{building_id}/floors/{floor_id}", status_code=204,
               summary="Yönetici: katı sil (kayıtlı hane yoksa)")
def delete_floor(building_id: str, floor_id: str,
                 grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                 s: Session = Depends(get_db)):
    f = _floor_in(grant.building, floor_id, s)
    if {a.id for a in f.apartments} & registered_apartment_ids(s, grant.building.id):
        raise HTTPException(409, "Bu katta kayıtlı hane var; önce haneler ayrılmalı.")
    s.delete(f)
    s.commit()
    return Response(status_code=204)


# --- daire ---------------------------------------------------------------------------

@router.get("/buildings/{building_id}/apartments", response_model=list[sc.ApartmentOut],
            response_model_exclude_none=True, summary="Daireleri listele")
def list_apartments(building_id: str,
                    grant: Grant = Depends(building_permission(Action.BUILDING_VIEW)),
                    s: Session = Depends(get_db)):
    now = auth_now()
    reg = registered_apartment_ids(s, grant.building.id)
    return [_apartment_out(a, f, grant.view, reg, now)
            for f in grant.building.floors for a in f.apartments]


@router.post("/buildings/{building_id}/floors/{floor_id}/apartments", status_code=201,
             response_model=sc.ApartmentOut, summary="Yönetici: kata daire ekle")
def add_apartment(building_id: str, floor_id: str, data: sc.ApartmentCreate,
                  grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                  s: Session = Depends(get_db)):
    now = auth_now()
    b = grant.building
    f = _floor_in(b, floor_id, s)
    if len(f.apartments) >= sc.MAX_APARTMENTS_PER_FLOOR:
        raise HTTPException(422, f"Bir katta en çok {sc.MAX_APARTMENTS_PER_FLOOR} daire olabilir.")
    number = data.apartment_number or _next_numbers(_used_numbers(s, b.id), 1)[0]
    position = data.position or (max((a.position or 0 for a in f.apartments), default=0) + 1)
    a = Apartment(building_id=b.id, floor_id=f.id, apartment_number=number, position=position,
                  facade=data.facade, window_view=data.window_view, created_at=now, updated_at=now)
    s.add(a)
    _commit(s, "Daire eklenemedi: daire numarası ya da kattaki sıra zaten kullanılıyor.")
    return _apartment_out(a, f, View.FULL_ADMIN, set(), now)


@router.patch("/buildings/{building_id}/apartments/{apartment_id}",
              response_model=sc.ApartmentOut, summary="Yönetici: daireyi düzenle")
def update_apartment(building_id: str, apartment_id: str, data: sc.ApartmentUpdate,
                     grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                     s: Session = Depends(get_db)):
    now = auth_now()
    a = _apartment_in(grant.building, apartment_id, s)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("apartment_number", "") is None:
        raise HTTPException(422, "Daire numarası boş olamaz.")
    for k, v in changes.items():
        setattr(a, k, v)
    a.updated_at = now
    _commit(s, "Daire güncellenemedi: daire numarası ya da kattaki sıra zaten kullanılıyor.")
    reg = registered_apartment_ids(s, grant.building.id)
    return _apartment_out(a, a.floor, View.FULL_ADMIN, reg, now)


@router.delete("/buildings/{building_id}/apartments/{apartment_id}", status_code=204,
               summary="Yönetici: daireyi sil (kayıtlı hane yoksa)")
def delete_apartment(building_id: str, apartment_id: str,
                     grant: Grant = Depends(building_permission(Action.BUILDING_EDIT)),
                     s: Session = Depends(get_db)):
    a = _apartment_in(grant.building, apartment_id, s)
    if a.id in registered_apartment_ids(s, grant.building.id):
        raise HTTPException(409, "Bu dairede kayıtlı hane var; önce hane ayrılmalı.")
    s.delete(a)
    s.commit()
    return Response(status_code=204)


# --- daire katılım kodu --------------------------------------------------------------

def issue_code(s: Session, settings: Settings, a: Apartment, now: datetime) -> sc.JoinCodeOut:
    """Yeni kod üretir; eski kod (varsa) anında geçersiz olur. Kodun kendisi saklanmaz."""
    for _ in range(3):   # özet çakışması pratikte olmaz; yine de güvenli tekrar
        code = new_invite_code()
        a.join_code_hash = hash_join_code(code, settings.secret_key)
        a.join_code_created_at = now
        a.join_code_expires_at = now + timedelta(days=settings.join_code_days)
        a.updated_at = now
        try:
            with s.begin_nested():
                s.flush()
            return sc.JoinCodeOut(apartment_id=a.id, apartment_number=a.apartment_number,
                                  code=code, expires_at=a.join_code_expires_at)
        except IntegrityError:
            continue
    raise HTTPException(500, "Kod üretilemedi, yeniden deneyin.")


@router.post("/buildings/{building_id}/apartments/{apartment_id}/join-code", status_code=201,
             response_model=sc.JoinCodeOut,
             summary="Yönetici: daire kodu üret / yenile (eski kod geçersiz olur)")
def new_join_code(building_id: str, apartment_id: str,
                  grant: Grant = Depends(building_permission(Action.JOIN_CODES_MANAGE)),
                  s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    a = _apartment_in(grant.building, apartment_id, s)
    out = issue_code(s, settings, a, auth_now())
    s.commit()
    return out


@router.delete("/buildings/{building_id}/apartments/{apartment_id}/join-code", status_code=204,
               summary="Yönetici: daire kodunu iptal et")
def revoke_join_code(building_id: str, apartment_id: str,
                     grant: Grant = Depends(building_permission(Action.JOIN_CODES_MANAGE)),
                     s: Session = Depends(get_db)):
    a = _apartment_in(grant.building, apartment_id, s)
    a.join_code_hash = a.join_code_created_at = a.join_code_expires_at = None
    a.updated_at = auth_now()
    s.commit()
    return Response(status_code=204)


@router.post("/buildings/{building_id}/join-codes", status_code=201,
             response_model=list[sc.JoinCodeOut],
             summary="Yönetici: tüm dairelere kod üret (dağıtım listesi)")
def bulk_join_codes(building_id: str, data: sc.BulkJoinCodesIn,
                    grant: Grant = Depends(building_permission(Action.JOIN_CODES_MANAGE)),
                    s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    now = auth_now()
    out = []
    for f in grant.building.floors:
        for a in f.apartments:
            if data.only_missing and _code_status(a, now).active:
                continue
            out.append(issue_code(s, settings, a, now))
    s.commit()
    return out
