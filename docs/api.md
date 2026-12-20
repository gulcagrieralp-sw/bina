# API notları

Sunucu: FastAPI (`backend/app`). Canlı belge: sunucu çalışırken `/docs`. Zamanlar UTC döner.

Kimlik başlıkları:

- `X-Device-Token`: sakinin telefonu (`POST /devices/register` ile alınır; şifre yok).
- `Authorization: Bearer <belirteç>`: yönetici ve ekip hesabı (`POST /auth/verify`).

## Uç noktalar (şu an çalışan)

| Grup | Uçlar |
|---|---|
| Kimlik | `POST /devices/register`, `POST /join` (daire kodu), `POST /auth/magic-link`, `POST /auth/verify`, `GET /me`, `DELETE /me` |
| Bina (yönetici) | `GET /buildings/lookup`, `POST /buildings`, `GET /buildings/mine`, `GET /buildings/{id}/units`, `POST /units/{id}/regenerate-code`, `POST /units/{id}/vacate`, `POST /buildings/{id}/events`, `POST /buildings/{id}/events/close` |
| Hane | `PUT /me/profile`, `PUT /units/{id}/plan` (telefonsuz kişiler dahil), `POST /persons/{id}/needs`, `POST /me/health-consent`, `POST /households/{id}/confirm`, `POST /units/{id}/leave`, `DELETE /units/{id}/persons/{pid}`, `POST /me/placement`, `POST /units/{id}/guests`, `POST /vacate-requests/{id}/object` |
| Yoklama | `POST /reports`, `GET /buildings/{id}/state?since=`, `GET /buildings/{id}/handover`, `GET /me/alerts`, `POST /alerts/{id}/respond` |
| Dış bildirim | `GET /nearby-buildings`, `POST /buildings/{id}/external-reports`, `POST /unregistered-reports` |
| Ekip (aktif olayda) | `GET /city-map`, `GET /team/buildings/{id}`, `POST /buildings/{id}/handover/claim` |
| Canlı | `WS /ws/buildings/{id}?device_token=..&account_token=..` (yoksa 5 sn'de bir `/state?since=`) |
| Demo (`BK_DEMO=1`) | `POST /demo/reset`, `POST /demo/quake` (sahte resmi bildirim), `POST /demo/clock`, `POST /demo/claim-device` |
| Sistem | `GET /health` |

## Kim ne görür (sunucuda ayrılır)

| Soran | Görür |
|---|---|
| Aynı hane | İsimler, odalar, özel durumlar |
| Aynı binadan komşu, aktif olay varken | Kat, daire, oda, yaş grupları, özel durumlar; isim yok |
| Aynı binadan komşu, olay yokken | Yalnızca kayıt durumu |
| Yönetici | Yalnızca kayıt durumu; oda ve kişi yok |
| Ekip | Yalnızca aktif olay varken; her erişim `access_log`'a yazılır; iletişim bilgisi yok |

## Planlanan

- `PUT /buildings/{id}/floors`: kat başına farklı daire sayısı ve kapı numarası.
- `GET/POST/DELETE /me/addresses` (ek adres) ve `PUT /me/location` (aktif konum): ayrı tutulur;
  adres eklemek kişiyi o binanın sakini yapmaz.
- `POST /buildings/{id}/neighbor-statements`: komşu beyanı, en fazla "muhtemelen güvende".
- `GET /system/detection-status`: gerçek deprem kaynağı bağlı değil (`official_feed: not_connected`).
- `POST /devices/{id}/push-token`: FCM ile "yoklama başladı" bildirimi (kişisel veri içermez).
