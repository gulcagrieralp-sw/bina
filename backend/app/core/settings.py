"""Ortam ayarları (.env.example'a bakın). Kodda gizli anahtar yoktur.

Değerler ortam değişkenlerinden okunur. Repo kökünde bir .env dosyası varsa o da yüklenir;
ortamda zaten tanımlı olan değişken .env'deki değeri ezer (dağıtımda .env kullanılmaz).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]   # binam/


def load_env() -> None:
    env = ROOT / ".env"
    if env.is_file():
        from dotenv import load_dotenv

        load_dotenv(env, override=False)


@dataclass
class Settings:
    db_url: str | None = None
    secret_key: str = "gelistirme-anahtari-degistir"
    magic_link_mode: str = "console"      # console: bağlantı e-posta yerine konsola yazılır
    demo_mode: bool = True                # /demo uçları açık
    base_url: str = "https://localhost:8000"

    @classmethod
    def from_env(cls) -> "Settings":
        load_env()
        return cls(
            db_url=os.environ.get("DATABASE_URL"),   # boşsa sqlite:///data/binakarti.db
            secret_key=os.environ.get("BK_SECRET_KEY", cls.secret_key),
            magic_link_mode=os.environ.get("BK_MAGIC_LINK_MODE", "console"),
            demo_mode=os.environ.get("BK_DEMO", "1") == "1",
            base_url=os.environ.get("BK_BASE_URL", cls.base_url),
        )
