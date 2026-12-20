"""Kimlik doğrulama (kim?) ve yetkilendirme (neye erişebilir?) katmanı.

- passwords.py  scrypt şifre özeti (düz şifre saklanmaz)
- tokens.py     erişim belirteci (imzalı, kısa) ve yenileme belirteci (özeti saklanır)
- service.py    cihaz kaydı, yönetici kaydı/girişi, yenileme, çıkış, geliştirici girişi
- deps.py       current_auth, require_roles
- policy.py     bina düzeyinde erişim kuralları (ACCESS_RULES), hane yöneticisi denetimi
- schemas.py    girdiler/çıktılar ve ekip görünümü süzgeci (TeamPersonView)
- cli.py        ekip / yönetici hesabı açma (komut satırı)

Ayrıntı ve erişim tablosu: docs/auth.md
"""
