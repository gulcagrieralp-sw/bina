"""Ortam ayarları (.env.example'a bakın). Kodda gizli anahtar yoktur.

Değerler ortam değişkenlerinden okunur. Repo kökünde bir .env dosyası varsa o da yüklenir;
ortamda zaten tanımlı olan değişken .env'deki değeri ezer (dağıtımda .env kullanılmaz).

BK_ENV=production iken güvensiz ayarlarla sunucu başlamaz (Settings.validate):
varsayılan/kısa gizli anahtar, demo uçları, geliştirici girişi, konsola yazılan giriş
bağlantısı ve "*" CORS reddedilir.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]   # binam/

DEFAULT_SECRET = "gelistirme-anahtari-degistir"
MIN_PROD_SECRET_LEN = 32
ENVIRONMENTS = ("development", "test", "production")


class InsecureSettings(RuntimeError):
    """Üretim ortamında güvensiz ayar."""


def load_env() -> None:
    env = ROOT / ".env"
    if env.is_file():
        from dotenv import load_dotenv

        load_dotenv(env, override=False)


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


@dataclass
class Settings:
    db_url: str | None = None
    secret_key: str = DEFAULT_SECRET
    magic_link_mode: str = "console"      # console: bağlantı e-posta yerine konsola yazılır
    demo_mode: bool = True                # /demo uçları açık
    base_url: str = "https://localhost:8000"
    # --- Kimlik doğrulama (app/auth) ---
    env: str = "development"              # development | test | production
    access_token_minutes: int = 30        # kısa ömürlü erişim belirteci
    refresh_token_days: int = 30          # yönetici / ekip oturumu
    device_session_days: int = 365        # sakin cihazı (şifresiz)
    dev_auth: bool = False                # /v1/auth/dev/login — yalnızca development'ta açılır
    manager_signup: bool = True           # yönetici kendi hesabını açabilir
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    # --- Bina / daire katılım kodu ---
    join_code_days: int = 30              # üretilen daire kodunun geçerlilik süresi
    join_attempts_per_user: int = 10      # 15 dakikada en çok bu kadar hatalı kod (kullanıcı)
    join_attempts_per_ip: int = 30        # 15 dakikada en çok bu kadar hatalı kod (IP)
    # --- Yoklama ---
    # Olay başladıktan bu kadar dakika sonra hakkında hiçbir bilgi olmayan kişi "tehlikede"
    # gösterilir (otomatik; kaydedilmez, kişi bildirim yapınca kalkar).
    rollcall_danger_minutes: int = 15
    # --- Dış sağlayıcılar (app/alerts) ---
    # Gerçek entegrasyon yok: varsayılan "none" (bağlı değil). Bkz. docs/architecture.md.
    push_provider: str = "none"           # none | log (yalnızca development) | fcm
    # FCM servis hesabı JSON dosyasının yolu (Firebase konsolu → Hizmet hesapları). Repoya
    # konmaz; yalnızca BK_PUSH_PROVIDER=fcm iken okunur.
    fcm_credentials_file: str | None = None
    quake_feed: str = "none"              # none (AFAD / Kandilli uygulanmadı)

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def dev_auth_enabled(self) -> bool:
        """Geliştirici girişi iki şartla açılır: BK_DEV_AUTH=1 ve BK_ENV=development."""
        return self.dev_auth and self.env == "development"

    def validate(self) -> "Settings":
        if self.env not in ENVIRONMENTS:
            raise InsecureSettings(f"BK_ENV şunlardan biri olmalı: {', '.join(ENVIRONMENTS)}")
        from app.alerts.providers import check_provider_settings

        check_provider_settings(self)   # bilinmeyen / uygulanmamış sağlayıcı adını reddeder
        if self.access_token_minutes <= 0 or self.refresh_token_days <= 0 or self.device_session_days <= 0:
            raise InsecureSettings("Belirteç süreleri pozitif olmalı")
        if not self.is_production:
            return self
        problems = []
        if self.secret_key == DEFAULT_SECRET or len(self.secret_key) < MIN_PROD_SECRET_LEN:
            problems.append(f"BK_SECRET_KEY en az {MIN_PROD_SECRET_LEN} karakterlik rastgele bir değer olmalı")
        if self.demo_mode:
            problems.append("BK_DEMO=0 olmalı (demo uçları kimlik istemez)")
        if self.dev_auth:
            problems.append("BK_DEV_AUTH=0 olmalı")
        if self.magic_link_mode == "console":
            problems.append("BK_MAGIC_LINK_MODE=console üretimde kullanılamaz")
        if self.push_provider == "log":
            problems.append("BK_PUSH_PROVIDER=log yalnızca geliştirme içindir")
        if "*" in self.cors_origins:
            problems.append("BK_CORS_ORIGINS açıkça yazılmalı ('*' olamaz)")
        if problems:
            raise InsecureSettings("Üretim ayarları güvensiz: " + "; ".join(problems))
        return self

    @classmethod
    def from_env(cls) -> "Settings":
        load_env()
        env = os.environ.get("BK_ENV", "development").strip().lower()
        # Üretimde demo varsayılan olarak kapalıdır; açıkça açılırsa validate() reddeder
        demo_default = "0" if env == "production" else "1"
        origins = [o.strip() for o in os.environ.get("BK_CORS_ORIGINS", "*").split(",") if o.strip()]
        return cls(
            db_url=os.environ.get("DATABASE_URL"),   # boşsa sqlite:///data/binakarti.db
            secret_key=os.environ.get("BK_SECRET_KEY", DEFAULT_SECRET),
            magic_link_mode=os.environ.get("BK_MAGIC_LINK_MODE", "console"),
            demo_mode=_flag("BK_DEMO", demo_default),
            base_url=os.environ.get("BK_BASE_URL", cls.base_url),
            env=env,
            access_token_minutes=_int("BK_ACCESS_TOKEN_MINUTES", cls.access_token_minutes),
            refresh_token_days=_int("BK_REFRESH_TOKEN_DAYS", cls.refresh_token_days),
            device_session_days=_int("BK_DEVICE_SESSION_DAYS", cls.device_session_days),
            dev_auth=_flag("BK_DEV_AUTH", "0"),
            manager_signup=_flag("BK_MANAGER_SIGNUP", "1"),
            cors_origins=origins or ["*"],
            join_code_days=_int("BK_JOIN_CODE_DAYS", cls.join_code_days),
            join_attempts_per_user=_int("BK_JOIN_ATTEMPTS_PER_USER", cls.join_attempts_per_user),
            join_attempts_per_ip=_int("BK_JOIN_ATTEMPTS_PER_IP", cls.join_attempts_per_ip),
            rollcall_danger_minutes=_int("BK_ROLLCALL_DANGER_MINUTES",
                                         cls.rollcall_danger_minutes),
            push_provider=os.environ.get("BK_PUSH_PROVIDER", "none").strip().lower(),
            fcm_credentials_file=os.environ.get("BK_FCM_CREDENTIALS_FILE") or None,
            quake_feed=os.environ.get("BK_QUAKE_FEED", "none").strip().lower(),
        )
