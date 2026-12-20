"""Yeni veri modeli (Alembic ile kurulur). Buradaki içe aktarmalar tabloları Base.metadata'ya
kaydeder; Alembic env.py bu paketi içe aktarır.

Eski prototip tabloları ayrıdır: app/models/tables.py ("proto_" önekli, geçici).
"""

from app.db.base import Base

from .address import ActiveLocation, Address
from .auth import AccessLog, AuthSession
from .building import Apartment, Building, Floor
from .consent import Consent
from .enums import (
    AddressKind,
    AgeGroup,
    AuthMethod,
    BuildingStatus,
    ConsentKind,
    EventKind,
    EventStatus,
    Facade,
    HouseholdRole,
    LocationMode,
    ReportedStatus,
    ReporterRole,
    SessionKind,
    TriggerSource,
    UserRole,
    WindowView,
)
from .event import CheckIn, Event
from .household import Household, HouseholdMember
from .user import User

__all__ = [
    "Base", "User", "Building", "Floor", "Apartment", "Household", "HouseholdMember",
    "Address", "ActiveLocation", "Consent", "Event", "CheckIn", "AuthSession", "AccessLog",
    "AddressKind", "AgeGroup", "AuthMethod", "BuildingStatus", "ConsentKind", "EventKind",
    "EventStatus", "Facade", "HouseholdRole", "LocationMode", "ReportedStatus", "ReporterRole",
    "SessionKind", "TriggerSource", "UserRole", "WindowView",
]
