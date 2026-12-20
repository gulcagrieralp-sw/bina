# API notları

Sunucu: FastAPI (`backend/app`). Canlı belge: sunucu çalışırken `/docs`. Zamanlar UTC döner.

Yeni kimlik katmanı (`/v1/auth`) — ayrıntı, roller ve bina erişim tablosu: `docs/auth.md`.
Tüm yeni uç noktalar `Authorization: Bearer <erişim belirteci>` ister.

| Uç | Ne yapar |
|---|---|
| `POST /v1/auth/device` | Sakin: şifresiz cihaz kaydı (kişisel veri istenmez) |
| `POST /v1/auth/register` | Bina yöneticisi hesabı (e-posta + şifre; `BK_MANAGER_SIGNUP=1` ise) |
| `POST /v1/auth/login` | Yönetici / ekip girişi |
| `POST /v1/auth/refresh` | Yeni erişim belirteci (yenileme belirteci her seferinde değişir) |
| `POST /v1/auth/logout` | Oturumu kapat |
| `GET /v1/auth/me` | Kendi bilgisi |
| `POST /v1/auth/dev/login` | Yalnızca `BK_ENV=development` + `BK_DEV_AUTH=1`: şifresiz demo girişi |

Ekip hesabı uygulamadan açılamaz: `python -m app.auth.cli create-user --role rescue_team ...`

Eski prototip kimlik başlıkları (bina/yoklama uçları taşınınca kalkacak):

- `X-Device-Token`: sakinin telefonu (`POST /devices/register` ile alınır; şifre yok).
- `Authorization: Bearer <belirteç>`: yönetici ve ekip hesabı (`POST /auth/verify`).

## Bina ve sakin uç noktaları (/v1)

Tüm uç noktalar `Authorization: Bearer <erişim belirteci>` ister. Giriş yoksa 401 döner. Yetki tablosu: `docs/auth.md`. Hata yanıtları her zaman şu biçimdedir:
```json
{"detail": "Kod geçersiz ya da süresi dolmuş."}
{"detail": "Girdi hatalı", "errors": ["istek: enlem ve boylam birlikte verilmeli"]}
```

Durum kodları:

| Kod | Anlamı |
|---|---|
| 401 | Giriş yok |
| 403 | Yetki yok (ör. başka binanın yöneticisi) |
| 404 | Kayıt yok, ya da başkasına ait adres |
| 409 | Çakışma: numara zaten var, kayıtlı daire silinemez, son hane yöneticisi ayrılamaz |
| 422 | Girdi hatalı. Bilinmeyen alan da reddedilir (ör. `role`, `user_id`, `manager_user_id`). |
| 429 | Çok fazla hatalı daire kodu denemesi |

Yanıtlarda hiçbir zaman yer almayanlar:
- daire kodunun özeti
- kullanıcı kimliği
- e-posta
- cihaz kimliği

Daire kodunun kendisi yalnızca üretildiği yanıtta bir kez görünür.

### Bina (yönetici)

| Uç | Kim | Ne yapar |
|---|---|---|
| `POST /v1/buildings` | Yönetici rolü | Bina oluşturur. Oluşturan kişi binanın yöneticisi olur. Kat başına daire sayısı ayrı verilir. |
| `GET /v1/buildings/mine` | Yönetici rolü | Yönettiği binaların özetini verir. |
| `GET /v1/buildings/{id}` | Binanın yöneticisi, sakini; ekip yalnızca aktif olayda | Görünüm role göre süzülür (aşağıda). |
| `PATCH /v1/buildings/{id}` | Yalnızca o binanın yöneticisi | Ad, adres ve koordinatı değiştirir. Doğrulanmış binanın adresi değişmez. |
| `POST /v1/buildings/{id}/floors` | Yönetici | Kat ekler: `floor_number`, `label`, `apartment_count`, isteğe bağlı `apartment_numbers`. |
| `PATCH /v1/buildings/{id}/floors/{floor_id}` | Yönetici | Kat etiketini değiştirir. |
| `DELETE /v1/buildings/{id}/floors/{floor_id}` | Yönetici | Katı siler. Katta kayıtlı hane varsa 409. |
| `GET /v1/buildings/{id}/apartments` | Bina ayrıntısıyla aynı | Daireleri düz liste olarak verir. |
| `POST /v1/buildings/{id}/floors/{floor_id}/apartments` | Yönetici | Kata daire ekler. Numara verilmezse ilk boş numara kullanılır. |
| `PATCH /v1/buildings/{id}/apartments/{apartment_id}` | Yönetici | Numara, sıra, cephe ve pencere yönünü değiştirir. |
| `DELETE /v1/buildings/{id}/apartments/{apartment_id}` | Yönetici | Daireyi siler. Kayıtlı hane varsa 409. |
| `POST /v1/buildings/{id}/apartments/{apartment_id}/join-code` | Yönetici (kayıt tutulur) | Daire kodu üretir ya da yeniler. Eski kod anında geçersiz olur. |
| `DELETE /v1/buildings/{id}/apartments/{apartment_id}/join-code` | Yönetici (kayıt tutulur) | Daire kodunu iptal eder. |
| `POST /v1/buildings/{id}/join-codes` | Yönetici (kayıt tutulur) | Tüm dairelere kod üretir. `{"only_missing": true}` yalnızca kodu olmayan dairelere üretir. |

`GET /v1/buildings/{id}` yanıtı kimin istediğine göre değişir:

| İsteyen | `registered` | `join_code` durumu |
|---|---|---|
| Yönetici | var | var |
| Sakin | var | yok |
| Ekip | yok | yok |

Kimse isim, hane ya da kişi bilgisi görmez. `registered`, dairede kayıtlı bir hane olup olmadığını gösterir; hanede kimin olduğunu göstermez.

**Bina oluşturma** — `POST /v1/buildings`. Bu örnekte kat başına daire sayısı farklıdır:
```json
{
  "name": "Moda Apt.", "province": "İstanbul", "district": "Kadıköy",
  "neighborhood": "Moda Mah.", "street": "Ferit Tek Sk.", "door_no": "12",
  "latitude": 40.98, "longitude": 29.03,
  "floors": [
    {"floor_number": 0, "label": "Zemin", "apartment_count": 1},
    {"floor_number": 1, "apartment_count": 2},
    {"floor_number": 2, "apartment_count": 1, "apartment_numbers": ["4A"]}
  ]
}
```

Kurallar:
- Koordinat isteğe bağlıdır. Verilirse enlem ve boylam birlikte verilir.
- Numara verilmeyen daireler bina genelinde 1, 2, 3… diye numaralanır.
- Kat aralığı −10 ile 200 arasıdır. Bir katta 0–40 daire olabilir; bir binada en çok 500 daire.

Yanıt `201` (kısaltılmış):
```json
{
  "id": "e280eb28-…", "name": "Moda Apt.",
  "address": {"province": "İstanbul", "district": "Kadıköy", "neighborhood": "Moda Mah.",
              "street": "Ferit Tek Sk.", "door_no": "12"},
  "latitude": 40.98, "longitude": 29.03, "status": "draft",
  "floor_count": 3, "apartment_count": 4, "your_relation": "manager",
  "floors": [
    {"id": "ca0f2504-…", "floor_number": 1, "label": null, "apartments": [
      {"id": "5787409c-…", "apartment_number": "2", "floor_id": "ca0f2504-…", "floor_number": 1,
       "position": 1, "facade": null, "window_view": null, "registered": false,
       "join_code": {"active": false, "created_at": null, "expires_at": null}},
      {"id": "5ca784db-…", "apartment_number": "3", "…": "…"}
    ]}
  ]
}
```

**Daire kodu üretme** — `POST /v1/buildings/{id}/apartments/{apartment_id}/join-code` → `201`:
```json
{"apartment_id": "5787409c-…", "apartment_number": "2", "code": "SPH8-NZPC",
 "expires_at": "2027-01-19T12:49:40Z"}
```

Kod nasıl çalışır:
- **Biçim:** 8 karakter. Alfabede birbirine karışan karakterler yoktur (0/O, 1/I/L); yaklaşık 2^39 olasılık var.
- **Saklama:** Sunucuda yalnızca HMAC-SHA256 özeti tutulur. Kodun kendisi hiçbir tabloda yoktur ve sonradan yeniden gösterilemez.
- **Süre:** Varsayılan geçerlilik 30 gündür (`BK_JOIN_CODE_DAYS`).
- **Yanlış deneme sınırı:** 15 dakikada kullanıcı başına 10, IP başına 30 yanlış deneme. Sınır aşılınca 429 döner (`BK_JOIN_ATTEMPTS_PER_USER`, `BK_JOIN_ATTEMPTS_PER_IP`).

### Sakin: katılma ve hane

| Uç | Kim | Ne yapar |
|---|---|---|
| `POST /v1/join` | Giriş yapmış herkes | Daire koduyla haneye katılır. Sakinlik **yalnızca** böyle oluşur. |
| `GET /v1/me/households` | Kendisi | Üyesi olduğu haneleri ve bunların daire/bina bilgisini verir. |
| `GET /v1/households/{id}/members` | Yalnızca o hanenin üyeleri | Üyeleri listeler (isimler dahil). Bina yöneticisi ve ekip göremez. |
| `POST /v1/households/{id}/members` | Hane yöneticisi | Hesapsız üye ekler: bebek, çocuk ya da telefonu olmayan kişi. |
| `PATCH /v1/households/{id}/members/{member_id}` | Hane yöneticisi: herkes; üye: yalnızca kendisi | Ad, yaş grubu, telefon durumu ve cephe. `role` alanını yalnızca hane yöneticisi değiştirebilir. |
| `DELETE /v1/households/{id}/members/{member_id}` | Hane yöneticisi ya da kişinin kendisi | Üyeyi çıkarır ya da kişi haneden ayrılır. Son hane yöneticisi, başka üye varken ayrılamaz (409). |

Hane kuralları:
- **İlk katılan:** Bir daireye ilk katılan kişi hane yöneticisi olur; sonrakiler üye olur.
- **Kod paylaşımı:** Kod, aynı dairenin herkesi için ortaktır ve süresi bitene ya da yenilenene kadar geçerlidir.
- **Çıkarma:** Çıkarılan üye silinmez, "ayrıldı" olarak işaretlenir. Aynı kişi yeniden katılırsa eski kaydı etkinleşir.

**Katılma** — `POST /v1/join`. Tire ve büyük/küçük harf fark etmez:
```json
{"code": "sph8nzpc", "display_name": "Ayşe", "age_group": "adult"}
```
Yanıt `201`:
```json
{
  "household_id": "1e3d6f7e-…", "my_member_id": "a3e38afc-…", "my_role": "manager",
  "building": {"id": "e280eb28-…", "name": "Moda Apt.", "address": {"province": "İstanbul", "…": "…"}},
  "apartment": {"id": "5787409c-…", "apartment_number": "2", "floor_number": 1, "floor_label": null},
  "member_count": 1
}
```
Hatalar:
- Yanlış ya da süresi dolmuş kod: `404 {"detail": "Kod geçersiz ya da süresi dolmuş."}`
- Zaten üye: `409`.

**Telefonsuz üye ekleme** — `POST /v1/households/{id}/members`. `has_phone` varsayılan olarak `false`, `display_name` isteğe bağlıdır:
```json
{"display_name": "Deniz", "age_group": "baby"}
```
Yanıt `201`:
```json
{"id": "8392b993-…", "display_name": "Deniz", "role": "dependent", "age_group": "baby",
 "has_phone": false, "has_account": false, "is_me": false,
 "managed_by_member_id": "a3e38afc-…", "usual_facade": null}
```

`age_group` değerleri:
- `adult`
- `child`
- `baby`
- `elderly`

`usual_facade` değerleri:
- `north`
- `east`
- `south`
- `west`

### Ek adres ve aktif konum (yalnızca sahibi)

| Uç | Ne yapar |
|---|---|
| `GET /v1/me/addresses` | Ek adresleri listeler |
| `POST /v1/me/addresses` | Ek adres ekler (en çok 10). Aynı etiket iki kez kullanılamaz (409). |
| `PATCH /v1/me/addresses/{id}` | Adresi düzenler |
| `DELETE /v1/me/addresses/{id}` | Adresi siler. Seçili konum bu adresse konum `unknown` olur. |
| `GET /v1/me/location` | Seçili konumu verir. Hiç seçilmediyse `{"mode": "unknown"}`. |
| `PUT /v1/me/location` | Konum seçer (aşağıdaki modlardan biri) |

`PUT /v1/me/location` modları:

| Mod | Ne seçer | Gerekli alan |
|---|---|---|
| `home` | Kendi hanesi | `household_id` |
| `saved_address` | Kendi ek adresi | `address_id` |
| `away` | Uzakta | — |
| `unknown` | Bilinmiyor | — |

Ek adres **bina katılımı değildir**:
- `building_id` ile bir binaya bağlansa bile kişiyi o binanın sakini yapmaz.
- O binanın hiçbir verisine erişim vermez.
- Bina yöneticisinin listesinde "kayıtlı" olarak görünmez.

Başkasının adresine yapılan istek 404 döner. Böylece adresin var olup olmadığı da belli olmaz.

**Ek adres ekleme** — `POST /v1/me/addresses`. `kind` şunlardan biridir:
- `home`
- `work`
- `school`
- `family`
- `other`

```json
{"label": "İş", "kind": "work", "address_text": "Büyükdere Cd. No:1, Şişli",
 "latitude": 41.08, "longitude": 29.01}
```
Yanıt `201`:
```json
{"id": "e46956be-…", "label": "İş", "kind": "work", "address_text": "Büyükdere Cd. No:1, Şişli",
 "latitude": 41.08, "longitude": 29.01, "building_id": null, "created_at": "2026-12-20T12:49:40Z"}
```

**Konum seçme** — `PUT /v1/me/location`:
```json
{"mode": "saved_address", "address_id": "e46956be-…"}
```
Yanıt `200`:
```json
{"mode": "saved_address", "household_id": null, "address_id": "e46956be-…",
 "selected_at": "2026-12-20T12:49:40Z", "valid_until": null}
```

## Eski prototip uç noktaları (yeni modele taşınınca kalkacak)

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

- `/v1` yoklama: olay başlatma/kapatma, yoklama bildirimi, bina durum ekranı, ekip özeti
  (`TeamPersonView` süzgeciyle).
- Hane üyesi sağlık bilgisi ve onayı (`consents`).
- `POST /buildings/{id}/neighbor-statements`: komşu beyanı, en fazla "muhtemelen güvende".
- `GET /system/detection-status`: gerçek deprem kaynağı bağlı değil (`official_feed: not_connected`).
- `POST /devices/{id}/push-token`: FCM ile "yoklama başladı" bildirimi (kişisel veri içermez).
