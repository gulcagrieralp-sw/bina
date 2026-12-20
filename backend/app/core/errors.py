"""Hatalı girdide 422 ve Türkçe açıklama; sunucu çökmez."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_FIELD_TR = {
    "code": "daire kodu", "email": "e-posta", "floors": "kat sayısı", "units": "daireler",
    "count": "kişi sayısı", "lat": "enlem", "lng": "boylam", "status": "durum", "name": "ad",
    "province": "il", "district": "ilçe", "neighborhood": "mahalle", "street": "sokak",
    "door_no": "kapı no", "type": "daire tipi", "facade": "cephe", "floor": "kat",
    "reports": "bildirimler", "kind": "tür", "hours": "süre", "public_key": "cihaz anahtarı",
}

_TYPE_TR = {
    "missing": "zorunlu alan eksik",
    "greater_than": "{gt} değerinden büyük olmalı",
    "greater_than_equal": "en az {ge} olmalı",
    "less_than": "{lt} değerinden küçük olmalı",
    "less_than_equal": "en fazla {le} olmalı",
    "string_too_short": "en az {min_length} karakter olmalı",
    "string_too_long": "en fazla {max_length} karakter olmalı",
    "too_short": "en az {min_length} öğe olmalı",
    "too_long": "en fazla {max_length} öğe olmalı",
    "int_parsing": "tam sayı olmalı",
    "int_type": "tam sayı olmalı",
    "float_parsing": "sayı olmalı",
    "float_type": "sayı olmalı",
    "bool_parsing": "evet/hayır olmalı",
    "string_type": "metin olmalı",
    "literal_error": "şunlardan biri olmalı: {expected}",
    "enum": "şunlardan biri olmalı: {expected}",
    "datetime_parsing": "geçerli bir tarih-saat olmalı",
    "datetime_from_date_parsing": "geçerli bir tarih-saat olmalı",
    "json_invalid": "geçersiz JSON",
    "model_attributes_type": "geçersiz veri",
    "dict_type": "nesne olmalı",
    "list_type": "liste olmalı",
    "string_pattern_mismatch": "biçimi geçersiz",
}


def _message(err: dict) -> str:
    loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query", "path")]
    field = " › ".join(_FIELD_TR.get(x, x) for x in loc) or "istek"
    if err.get("type") == "value_error":   # kendi doğrulayıcılarımız Türkçe mesaj üretir
        return f"{field}: {str(err.get('msg', '')).removeprefix('Value error, ')}"
    template = _TYPE_TR.get(err.get("type", ""))
    ctx = {k: str(v) for k, v in (err.get("ctx") or {}).items()}
    if template is None:
        text = "geçersiz değer"
    else:
        try:
            text = template.format(**ctx)
        except KeyError:
            text = template
    text = text.removeprefix("Value error, ")
    return f"{field}: {text}"


def install(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = [_message(e) for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": "Girdi hatalı", "errors": errors})

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):  # pragma: no cover - son çare
        import logging

        logging.getLogger("bina_karti").exception("Beklenmeyen hata", exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Beklenmeyen bir hata oluştu"})
