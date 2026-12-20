"""Daire kroki şablonları. Serbest çizim yoktur; hane sorumlusu yalnızca her yatak odasının
tarafını (sokak / arka) ve gece orada kimin uyuduğunu seçer."""

from __future__ import annotations

UNIT_TYPES = ("1+1", "2+1", "3+1", "4+1")


def template_rooms(unit_type: str) -> list[tuple[str, str]]:
    """(oda adı, tür) listesi."""
    if unit_type not in UNIT_TYPES:
        raise ValueError(f"Bilinmeyen daire tipi: {unit_type}")
    bedrooms = int(unit_type[0])
    if bedrooms == 1:
        rooms = [("Yatak odası", "bedroom")]
    else:
        rooms = [(f"Yatak odası {i}", "bedroom") for i in range(1, bedrooms + 1)]
    return rooms + [("Salon", "living"), ("Mutfak", "kitchen"), ("Banyo", "bath")]
