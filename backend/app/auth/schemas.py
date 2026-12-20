"""Kimlik uç noktalarının girdileri/çıktıları ve ekip görünümü süzgeci."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models import AgeGroup, Facade, UserRole


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RegisterIn(Strict):
    """Yönetici kaydı (Flutter: Hesap Oluştur). Rol alanı yoktur: bu yoldan yalnızca bina
    yöneticisi hesabı açılır."""

    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(default=None, min_length=3, max_length=60)


class LoginIn(Strict):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(Strict):
    refresh_token: str = Field(min_length=20, max_length=200)


class DevLoginIn(Strict):
    role: Literal["resident", "building_manager", "rescue_team"]


class UserOut(BaseModel):
    """Kullanıcının KENDİ bilgisi (yalnızca /v1/auth/me ve giriş yanıtında)."""

    id: str
    role: UserRole
    email: str | None = None
    display_name: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: int                 # erişim belirtecinin bitişi (Unix saniye)
    refresh_token: str
    refresh_expires_at: datetime
    user: UserOut


# --- Ekip görünümü süzgeci ---------------------------------------------------------

class TeamPersonView(BaseModel):
    """Ekibe gösterilen kişi satırı. Yalnızca kurtarma için gereken alanlar vardır; burada
    olmayan her alan (isim, telefon, e-posta, sağlık ayrıntısı, kimlik...) sessizce atılır.

    Sağlık bilgisi yerine tek bir işaret: needs_assistance ("taşınma/özel yardım gerekebilir").
    Bu işaret yalnızca kişi (ya da hesapsız üye için hane yöneticisi) sağlık onayı verdiyse
    true olabilir; hangi hastalık/cihaz olduğu ekip görünümüne çıkmaz.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    floor_number: int
    floor_label: str | None = None
    apartment_number: str
    facade: Facade | None = None
    age_group: AgeGroup
    # danger: süre doldu ve hiçbir bilgi yok (otomatik, status_source="system", doğrulanmamış)
    status: Literal["safe", "probably_safe", "needs_help", "not_in_building", "no_response",
                    "danger"]
    status_source: Literal["self", "household", "neighbor", "rescue_team", "outside",
                           "system"] | None = None
    last_update_at: datetime | None = None
    needs_assistance: bool = False
    # Durum komşu beyanına dayanıyorsa false (doğrulanmamış)
    verified: bool = False


TEAM_FIELDS = frozenset(TeamPersonView.model_fields)


def team_view(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Ekip uç noktaları kişi verisini YALNIZCA bu fonksiyondan geçirerek döndürür."""
    return [TeamPersonView.model_validate(dict(r)).model_dump(mode="json") for r in rows]
