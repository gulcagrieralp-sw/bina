"""Firebase Cloud Messaging (HTTP v1) ile push gönderimi.

Gereken (repoya GİRMEZ):
- Firebase projesindeki servis hesabı anahtarı (JSON). Yolu: BK_FCM_CREDENTIALS_FILE.
  Dosyada project_id, client_email ve private_key bulunmalı; yoksa sunucu başlamaz.

Gönderim:
- Her cihaz belirtecine ayrı istek (HTTP v1 toplu göndermeyi desteklemez), en çok 8 paralel,
  istek başına 10 sn zaman aşımı. Bina ölçeğinde (onlarca cihaz) birkaç saniye sürer.
- Android: yüksek öncelik, "rollcall_alarm" bildirim kanalı ve aynı adlı alarm sesi
  (mobil uygulama kanalı açılışta kurar). Kilit ekranında görünür; içerikte kişisel veri yoktur.
- Belirteç geçersizse (UNREGISTERED, SENDER_ID_MISMATCH, geçersiz belirteç biçimi) sonuçta
  `invalid_tokens` olarak döner; servis o cihazı devre dışı bırakır.
- Yeniden deneme YOK: geçici hatalar (UNAVAILABLE, INTERNAL, QUOTA_EXCEEDED) başarısız sayılır
  ve notification_dispatches'a yazılır.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.models.enums import DispatchStatus

from .providers import PushMessage, PushResult

if TYPE_CHECKING:
    from app.core.settings import Settings

log = logging.getLogger("bina_karti.alerts")

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
CHANNEL_ID = "rollcall_alarm"     # mobile/lib/push/push_service.dart ile aynı olmalı
SOUND = "rollcall_alarm"          # mobile/android/app/src/main/res/raw/rollcall_alarm.wav
TIMEOUT_S = 10
WORKERS = 8
INVALID_CODES = {"UNREGISTERED", "SENDER_ID_MISMATCH"}


def load_service_account(path: str | None) -> dict[str, Any]:
    """Anahtar dosyasını okur ve gerekli alanları denetler. Hata → ValueError (içerik yazılmaz)."""
    if not path:
        raise ValueError("BK_PUSH_PROVIDER=fcm için BK_FCM_CREDENTIALS_FILE (servis hesabı "
                         "JSON dosyasının yolu) gerekli.")
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"BK_FCM_CREDENTIALS_FILE bulunamadı: {p}")
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("BK_FCM_CREDENTIALS_FILE geçerli bir JSON değil.") from None
    missing = [k for k in ("type", "project_id", "client_email", "private_key")
               if not info.get(k)]
    if missing or info.get("type") != "service_account":
        raise ValueError("BK_FCM_CREDENTIALS_FILE bir Firebase servis hesabı anahtarı değil "
                         f"(eksik: {', '.join(missing) or 'type=service_account'}).")
    return info


def build_message(token: str, msg: PushMessage) -> dict[str, Any]:
    return {"message": {
        "token": token,
        "notification": {"title": msg.title, "body": msg.body},
        "data": {k: str(v) for k, v in msg.data.items()},
        "android": {
            "priority": "HIGH",
            "ttl": "3600s",
            "notification": {
                "channel_id": CHANNEL_ID,
                "sound": SOUND,
                "notification_priority": "PRIORITY_MAX",
                "visibility": "PUBLIC",
                "default_vibrate_timings": True,
                "tag": msg.data.get("event_id", "rollcall"),
            },
        },
        "apns": {"headers": {"apns-priority": "10"},
                 "payload": {"aps": {"sound": "default"}}},
    }}


def _error_code(body: Any) -> str:
    """FCM hata yanıtından kısa kod: errorCode (UNREGISTERED...) ya da status."""
    err = body.get("error", {}) if isinstance(body, dict) else {}
    for d in err.get("details", []) or []:
        if isinstance(d, dict) and d.get("errorCode"):
            return str(d["errorCode"])
    return str(err.get("status") or "UNKNOWN")


class FcmPush:
    name = "fcm"
    configured = True

    def __init__(self, project_id: str, credentials: Any, session: Any = None):
        import requests

        self.project_id = project_id
        self._creds = credentials
        self._session = session or requests.Session()
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings: "Settings") -> "FcmPush":
        from google.oauth2 import service_account

        info = load_service_account(settings.fcm_credentials_file)
        creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        return cls(info["project_id"], creds)

    def _access_token(self) -> str:
        with self._lock:
            if not self._creds.valid:
                from google.auth.transport.requests import Request

                self._creds.refresh(Request())
            return self._creds.token

    def _send_one(self, token: str, msg: PushMessage, access: str) -> str | None:
        """None: iletildi. Aksi halde hata kodu."""
        try:
            r = self._session.post(
                SEND_URL.format(project=self.project_id),
                headers={"Authorization": f"Bearer {access}",
                         "Content-Type": "application/json; charset=utf-8"},
                data=json.dumps(build_message(token, msg)), timeout=TIMEOUT_S)
        except Exception as e:   # ağ hatası
            return f"NETWORK_{type(e).__name__}"
        if 200 <= r.status_code < 300:
            return None
        try:
            body = r.json()
        except ValueError:
            body = {}
        code = _error_code(body)
        if code == "INVALID_ARGUMENT" and "registration token" in json.dumps(body).lower():
            return "INVALID_TOKEN"
        return code

    def send(self, tokens: list[str], message: PushMessage) -> PushResult:
        if not tokens:
            return PushResult(DispatchStatus.NO_RECIPIENTS)
        access = self._access_token()   # kimlik hatası → istisna → servis "failed" yazar
        with ThreadPoolExecutor(max_workers=min(WORKERS, len(tokens))) as pool:
            codes = list(pool.map(lambda t: self._send_one(t, message, access), tokens))
        errors = Counter(c for c in codes if c is not None)
        delivered = len(tokens) - sum(errors.values())
        invalid = tuple(t for t, c in zip(tokens, codes)
                        if c in INVALID_CODES or c == "INVALID_TOKEN")
        status = (DispatchStatus.SENT if not errors
                  else DispatchStatus.PARTIAL if delivered else DispatchStatus.FAILED)
        summary = ", ".join(f"{c}×{n}" for c, n in errors.most_common()) or None
        if errors:
            log.warning("FCM: %d/%d iletildi (%s)", delivered, len(tokens), summary)
        return PushResult(status, delivered=delivered, failed=sum(errors.values()),
                          error=summary and summary[:200], invalid_tokens=invalid)
