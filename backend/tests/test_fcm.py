"""FCM HTTP v1 gönderici: ağa çıkmadan, sahte HTTP oturumu ve sahte kimlikle."""

from __future__ import annotations

import json
import threading

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.alerts import messages
from app.alerts.fcm import CHANNEL_ID, FcmPush, build_message, load_service_account
from app.alerts.providers import build_push, check_provider_settings
from app.core.settings import InsecureSettings, Settings
from app.models import DispatchStatus, EventKind

SECRET = "s" * 40


class FakeCreds:
    def __init__(self):
        self.valid, self.token, self.refreshes = False, None, 0

    def refresh(self, _req):
        self.refreshes += 1
        self.valid, self.token = True, "ya29.sahte-erisim"


class FakeResp:
    def __init__(self, status: int, body: dict | None = None):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("gövde yok")
        return self._body


class FakeSession:
    """Belirtece göre yanıt verir; gönderilen istekleri saklar."""

    def __init__(self, answers: dict[str, object]):
        self.answers, self.posts, self.lock = answers, [], threading.Lock()

    def post(self, url, headers, data, timeout):
        body = json.loads(data)
        with self.lock:
            self.posts.append((url, headers, body))
        a = self.answers.get(body["message"]["token"], FakeResp(200, {"name": "ok"}))
        if isinstance(a, Exception):
            raise a
        return a


def err(status: str, code: str | None = None, msg: str = "") -> FakeResp:
    details = [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                "errorCode": code}] if code else []
    return FakeResp(400 if status == "INVALID_ARGUMENT" else 404,
                    {"error": {"status": status, "message": msg, "details": details}})


def msg():
    return messages.rollcall_started("ev-1", "b-1", EventKind.EARTHQUAKE)


def provider(answers=None):
    sess = FakeSession(answers or {})
    return FcmPush("bina-karti-test", FakeCreds(), session=sess), sess


def test_message_is_loud_high_priority_and_has_no_extra_data():
    m = build_message("tok-1", msg())["message"]
    a = m["android"]
    assert a["priority"] == "HIGH"
    assert a["notification"]["channel_id"] == CHANNEL_ID == a["notification"]["sound"]
    assert a["notification"]["visibility"] == "PUBLIC"
    assert m["notification"] == {"title": msg().title, "body": msg().body}
    assert set(m["data"]) == {"type", "template", "event_id", "building_id", "kind"}
    assert all(isinstance(v, str) for v in m["data"].values())


def test_all_delivered():
    p, sess = provider()
    r = p.send(["a" * 30, "b" * 30], msg())
    assert (r.status, r.delivered, r.failed, r.invalid_tokens) == (DispatchStatus.SENT, 2, 0, ())
    url, headers, _ = sess.posts[0]
    assert url.endswith("/projects/bina-karti-test/messages:send")
    assert headers["Authorization"] == "Bearer ya29.sahte-erisim"
    assert p._creds.refreshes == 1


def test_invalid_tokens_reported_and_errors_summarized_without_tokens():
    bad, gone, busy, ok = "bad" * 10, "gone" * 10, "busy" * 10, "ok" * 15
    p, _ = provider({
        gone: err("NOT_FOUND", "UNREGISTERED"),
        bad: err("INVALID_ARGUMENT", "INVALID_ARGUMENT",
                 "The registration token is not a valid FCM registration token"),
        busy: FakeResp(503, None),
    })
    r = p.send([bad, gone, busy, ok], msg())
    assert r.status == DispatchStatus.PARTIAL and (r.delivered, r.failed) == (1, 3)
    assert set(r.invalid_tokens) == {bad, gone}
    for t in (bad, gone, busy, ok):
        assert t not in (r.error or "")
    assert "UNREGISTERED×1" in r.error


def test_network_errors_fail_everything():
    t = "net" * 10
    p, _ = provider({t: ConnectionError("fcm.googleapis.com: bağlantı yok")})
    r = p.send([t], msg())
    assert (r.status, r.delivered, r.failed) == (DispatchStatus.FAILED, 0, 1)
    assert r.error == "NETWORK_ConnectionError×1" and r.invalid_tokens == ()


def test_no_tokens():
    p, sess = provider()
    assert p.send([], msg()).status == DispatchStatus.NO_RECIPIENTS and sess.posts == []


# --- servis hesabı anahtarı ----------------------------------------------------------

def fake_key(tmp_path, **over) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    info = {"type": "service_account", "project_id": "bina-karti-test",
            "private_key_id": "k1", "private_key": pem,
            "client_email": "push@bina-karti-test.iam.gserviceaccount.com",
            "token_uri": "https://oauth2.googleapis.com/token"} | over
    f = tmp_path / "sa.json"
    f.write_text(json.dumps(info), encoding="utf-8")
    return str(f)


@pytest.mark.parametrize("make, match", [
    (lambda t: None, "BK_FCM_CREDENTIALS_FILE"),
    (lambda t: str(t / "yok.json"), "bulunamadı"),
    (lambda t: (t / "x.json").write_text("{bozuk") and str(t / "x.json"), "geçerli bir JSON"),
    (lambda t: fake_key(t, type="authorized_user"), "servis hesabı anahtarı değil"),
    (lambda t: fake_key(t, private_key=""), "private_key"),
])
def test_bad_credentials_refuse_to_start(tmp_path, make, match):
    path = make(tmp_path)
    with pytest.raises(ValueError, match=match):
        load_service_account(path)
    s = Settings(secret_key=SECRET, demo_mode=False, env="test", push_provider="fcm",
                 fcm_credentials_file=path)
    with pytest.raises(InsecureSettings, match=match):
        check_provider_settings(s)


def test_valid_credentials_build_provider_without_network(tmp_path):
    s = Settings(secret_key=SECRET, demo_mode=False, env="test", push_provider="fcm",
                 fcm_credentials_file=fake_key(tmp_path))
    check_provider_settings(s)
    p = build_push(s)
    assert isinstance(p, FcmPush) and p.configured and p.project_id == "bina-karti-test"
