"""Personel hesabı açma (kurtarma ekibi ya da bina yöneticisi). Ekip hesabı uygulamadan
açılamaz; yalnızca sunucuya erişimi olan kişi bu komutla açar.

Repo kökünden:
    .\\.venv\\Scripts\\python -m app.auth.cli create-user --role rescue_team --email ekip@ornek.test
    (backend klasörü yolda olmalı: komut önce `cd backend` ile ya da PYTHONPATH=backend ile)

Şifre ekrana yazılmadan sorulur. Otomasyon için BK_NEW_USER_PASSWORD ortam değişkeni de
kullanılabilir. Şifre hiçbir yerde düz metin saklanmaz.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import UserRole

from .service import create_password_user


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.auth.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user", help="Ekip ya da yönetici hesabı aç")
    c.add_argument("--role", required=True, choices=["rescue_team", "building_manager"])
    c.add_argument("--email", required=True)
    c.add_argument("--name", default=None)
    args = ap.parse_args(argv)

    password = os.environ.get("BK_NEW_USER_PASSWORD") or getpass.getpass("Şifre: ")
    engine = get_engine()
    try:
        with Session(engine) as s:
            user = create_password_user(s, UserRole(args.role), args.email, password, args.name,
                                        datetime.now(timezone.utc))
            s.commit()
            print(f"Hesap açıldı: {user.email} ({user.role.value}) id={user.id}")
    except HTTPException as e:
        print(f"Hata: {e.detail}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
