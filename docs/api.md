# API notları

Sunucu: FastAPI (`backend/app`). Canlı belge: sunucu çalışırken http://localhost:8000/docs
(başlatma adımları README'de). Zamanlar UTC döner.

Yeni API (`/v1`) bölümleri:

| Bölüm | Durum |
|---|---|
| Kimlik (`/v1/auth`) | Uygulandı |
| Bina ve sakin | Uygulandı |
| Olay ve yoklama | Uygulandı; olay yalnızca elle başlar |
| Yakın bina, olay bildirimi, ekip öncelik özeti | Uygulandı |
| Yoklama bildirimi ve dış sağlayıcılar | Uygulandı: cihaz belirteci kaydı ve FCM gönderici. **Firebase projesi yapılandırılmadı** (`docs/push.md`); deprem akışı bağlı değil |
| Sağlık bilgisi / onay | Uygulanmadı (aşağıda "Planlanan") |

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

## Olay ve yoklama (/v1)

Uyulan ilkeler:
- **Bildirimler yalnızca eklenir.** Yeni bildirim eskisini değiştirmez. Gösterilen durum, kayıtlardan hesaplanır: aynı kişi için en son güvenilir bildirim (kişinin kendisi, hanesi ya da ekip) geçerlidir. Geçmiş, `GET /v1/households/{id}/check-ins` ile görülür.
- **Komşu beyanı** ayrı bir kayıttır:
  - Kaynağı `source: "neighbor"`, değeri `verified: false` olur.
  - En fazla `probably_safe` olabilir; komşu "güvende" ya da "binada değil" diyemez (veritabanı da engeller).
  - Kişinin kendi bildirimi gelince o geçerli olur; komşu beyanı silinmez.
- **Yanıt yok ve otomatik "tehlikede"** (ikisi de hesaplanır, **kaydedilmez**; kişinin cevabı sayılmaz):
  - Hakkında hiç bilgi yoksa durum önce `no_response` (yanıt yok) gösterilir.
  - Olay başladıktan `BK_ROLLCALL_DANGER_MINUTES` (varsayılan 15) dakika sonra hâlâ hiçbir bilgi yoksa durum `danger` (tehlikede) gösterilir. Kaynağı `system`, `verified: false` olur; ekranda "otomatik, doğrulanmamış" diye ayrılmalıdır.
  - `danger`, kişinin kendi yardım isteği olan `needs_help`'ten ayrı sayılır ve enkaz altında olma iddiası taşımaz.
  - Kişi, hanesi ya da ekip bildirim yapınca `danger` hemen kalkar. Komşu kişiyi gördüyse (`probably_safe`) otomatik `danger` gösterilmez.
  - Kimse `danger` diye bildirim gönderemez (422).
- **Olay** şimdilik elle başlar: yönetici başlatır, `trigger_source: "manual"` olur. Gerçek deprem kaynağı bağlı değildir. Olay açılınca yoklama bildirimi denenir; sonuç yanıtın `notification` alanındadır (bkz. "Yoklama bildirimi ve dış sağlayıcılar").
- **Erişim:**
  - Sakin görünümü yalnızca daire koduyla katılmış, hâlâ hanede olan kişilere açılır. Üyeliği yoksa 403 döner.
  - Ekip yalnızca aktif olay varken girebilir ve her erişimi kayda geçer.

| Uç | Kim | Ne yapar |
|---|---|---|
| `POST /v1/buildings/{id}/events` | Binanın yöneticisi | Olay başlatır: `{"kind": "earthquake"}` ya da `{"kind": "drill"}` (tatbikat). Aktif olay varsa 409. Yanıt olay + `notification` (bildirim denemesinin sonucu). |
| `POST /v1/buildings/{id}/events/{event_id}/close` | Binanın yöneticisi | Olayı kapatır; ekip erişimi ve yeni bildirimler de kapanır. |
| `GET /v1/buildings/{id}/events/active` | Sakin, yönetici; ekip yalnızca olayda | `{"event": {…}}` ya da `{"event": null}` döner. |
| `POST /v1/buildings/{id}/check-ins` | Sakin (aktif olayda), ekip | Yoklama bildirimi: `safe` (güvende), `needs_help` (yardım lazım) ya da `not_in_building` (binada değil). |
| `POST /v1/buildings/{id}/neighbor-statements` | Aynı binanın sakini (aktif olayda) | Gördüğü daire ya da kişi için "muhtemelen güvende" der. Kendi dairesi için kullanılamaz. |
| `GET /v1/buildings/{id}/roll-call` | Sakin, yönetici; ekip yalnızca olayda | Bina yoklama görünümü; içeriği role göre süzülür (aşağıda). |
| `GET /v1/buildings/{id}/roll-call/map` | Yönetici; ekip yalnızca olayda. Sakin `403` | Yoklama haritası: kişi başına isimsiz nokta (aşağıda). |
| `POST /v1/help-map/nearby` | Giriş yapmış herkes (kayıtsız cihaz dahil) | Yakındaki binalarda yardım isteyenler: yalnızca "yardım lazım" noktaları + sayılar (aşağıda). |
| `GET /v1/households/{id}/check-ins?event_id=` | Yalnızca o hanenin üyeleri | Hanenin tüm bildirimleri, eskiden yeniye. |

**Kim kimin adına bildirebilir** (`check-ins`):

| Bildiren | Kimin adına | `source` |
|---|---|---|
| Kişinin kendisi | Kendisi | `self` |
| Hane yöneticisi | Hanedeki herkes | `household` |
| Hanenin diğer üyeleri | Yalnızca hesapsız üyeler (bebek, çocuk, telefonsuz) | `household` |
| Ekip | Binadaki herkes | `rescue_team` |

Komşu ve dışarıdan biri bu uçla bildirim yapamaz (403).

**Yoklama bildirimi** — `POST /v1/buildings/{id}/check-ins`:
```json
{"id": "ea837883-10cd-4cdf-90ad-d0b586e50154",
 "subject_member_id": "267d459f-…", "status": "needs_help",
 "note": "Beşikte, kuzey oda", "reporter_self_status": "not_in_building",
 "reported_at": "2026-12-20T01:18:00Z"}
```

İsteğe bağlı **`location`** (kişi "konumumla gönder" seçtiyse, 0007):
`{"latitude": 40.7576, "longitude": 30.3794, "accuracy_m": 12}`. Yanıtta yalnızca
`location_shared: true/false` döner; konumun kendisi yalnızca harita ucunda görünür.

Alanlar:
- **`id`:** Telefonda üretilen UUID. İnternet gidip gelirse aynı bildirim yeniden gönderilir:
  - Aynı içerikle gelirse `200` ve eski kayıt döner; bildirim iki kez sayılmaz.
  - Farklı içerikle gelirse `409`.
- **`note`:** En çok 280 karakter.
- **`reporter_self_status`:** Başkası adına bildirirken bildirenin kendi durumu. İsteğe bağlı.
- **`reported_at`:** Telefondaki an. Çevrimdışı gönderim için isteğe bağlıdır; gelecekte ya da olaydan önce olamaz.

Yanıt `201`. Bildirenin kimliği yer almaz; yalnızca türü (`source`) ve `reported_by_me` döner:
```json
{"id": "ea837883-…", "event_id": "c3b1b2d4-…", "subject_member_id": "267d459f-…",
 "apartment_id": "1631b001-…", "status": "needs_help", "source": "household", "verified": true,
 "reported_by_me": true, "note": "Beşikte, kuzey oda", "reporter_self_status": "not_in_building",
 "reported_at": "2026-12-20T01:18:00Z", "received_at": "2026-12-20T01:18:02Z"}
```

**Komşu beyanı** — `POST /v1/buildings/{id}/neighbor-statements`. `subject_member_id` verilmezse beyan yalnızca daire içindir:
```json
{"id": "8063a57d-…", "apartment_id": "1631b001-…", "subject_member_id": "2c256271-…",
 "note": "Bahçede gördüm"}
```

Yanıt: `status: "probably_safe"`, `source: "neighbor"`, `verified: false`.

Daire için verilen beyan kişilerin durumunu değiştirmez. Daire satırında ayrıca gösterilir: `neighbor_statement: {"count": 1, "last_at": "…"}`.

**Yoklama haritası** — `GET /v1/buildings/{id}/roll-call/map`:
```json
{"event": {"id": "…", "kind": "earthquake", "is_simulated": true, "status": "active", …},
 "building": {"id": "…", "name": "Esentepe Apartmanı", "latitude": 40.7569, "longitude": 30.3781},
 "danger_after_minutes": 15,
 "summary": {"safe": 1, "needs_help": 1, "no_response": 0, "danger": 0, …},
 "points": [
   {"status": "needs_help", "source": "self", "verified": true, "latitude": 40.75685,
    "longitude": 30.37825, "accuracy_m": 15, "location_source": "shared",
    "apartment_number": "3", "floor_number": 2, "last_update_at": "2026-12-20T14:10:31Z"},
   {"status": "no_response", "source": null, "verified": false, "latitude": 40.7569,
    "longitude": 30.3781, "location_source": "building", "apartment_number": "5", …}],
 "unplaced": 0}
```
- Her kişi için bir nokta. `location_source: "shared"`: kişinin son güvenilir bildirimiyle
  paylaştığı konum. `"building"`: konum paylaşılmadı, binanın kayıtlı konumu.
- Bina konumu kayıtlı değilse ve kişi konum paylaşmadıysa nokta yoktur, `unplaced` sayılır.
- İsim, not, telefon, sağlık bilgisi dönmez. Sakinler başkalarının konumunu göremez (`403`).
- Mobil uygulama bunu gerçek harita (OpenStreetMap) üzerinde ısı haritası olarak gösterir.

**Yakındaki yardım haritası** — `POST /v1/help-map/nearby` (komşunun yardıma koşabilmesi için):
```json
{"latitude": 40.7576, "longitude": 30.3794, "radius_m": 1000}
```
Konum gövdede gelir, saklanmaz; `radius_m` 50–1000. Yanıt:
```json
{"radius_m": 1000,
 "buildings": [
   {"id": "…", "name": "Esentepe Apartmanı", "neighborhood": "Esentepe Mh.",
    "street": "Gül Sk.", "door_no": "12", "latitude": 40.7569, "longitude": 30.3781,
    "distance_m": 130, "event": {"kind": "earthquake", "is_simulated": true, …},
    "summary": {"safe": 1, "needs_help": 1, "no_response": 0, "danger": 0, …},
    "help_points": [
      {"latitude": 40.75685, "longitude": 30.37825, "accuracy_m": 9,
       "location_source": "shared", "floor_number": 2, "source": "self",
       "verified": true, "since": "2026-12-20T14:10:31Z"}]}]}
```
- Yalnızca **aktif olayı olan** binalar döner; olay yoksa liste boştur.
- Nokta yalnızca `needs_help` kişiler içindir. Güvende, yanıtsız ve "tehlikede (sistem)" kişiler
  yalnızca sayıdır; yerleri gösterilmez.
- İsim, not, daire numarası, telefon ve sağlık bilgisi dönmez. Kurtarana yol göstersin diye
  kat numarası döner.
- Kişi konum paylaşmadıysa nokta binanın kayıtlı konumudur (`location_source: "building"`).
- "Yardım lazım" kişinin ya da hanesinin beyanıdır; resmî doğrulama değildir.

**Bina yoklama görünümü** — `GET /v1/buildings/{id}/roll-call`. Hiçbir görünümde ekibe ve yöneticiye isim, not ya da kişi kimliği verilmez.

| `view` | Kim | İçerik |
|---|---|---|
| `manager` | Yönetici | Daire başına en az bilgi: numara, kat, kayıtlı mı, kişi sayısı, durum sayıları, son güncelleme. |
| `team` | Ekip, aktif olayda | Yöneticinin gördükleri + daire başına `team_people` satırları. Satırda yalnızca kat, daire, cephe, yaş grubu, durum, kaynak, doğrulanmış mı ve son güncelleme bulunur. |
| `resident` | Sakin | Diğer daireler yalnızca sayı olarak görünür. `my_household`: kendi hanesi isimlerle ve notlarla. |

Yönetici yanıtı (kısaltılmış):
```json
{
  "event": {"id": "c3b1b2d4-…", "kind": "earthquake", "trigger_source": "manual",
            "is_simulated": false, "status": "active", "started_at": "2026-12-20T01:17:00Z"},
  "view": "manager", "danger_after_minutes": 15,
  "summary": {"safe": 0, "probably_safe": 1, "needs_help": 1, "not_in_building": 0,
              "no_response": 0, "danger": 2},
  "apartments": [
    {"apartment_id": "1631b001-…", "apartment_number": "1", "floor_number": 0,
     "registered": true, "people": 3,
     "counts": {"safe": 0, "probably_safe": 1, "needs_help": 1, "not_in_building": 0,
                "no_response": 0, "danger": 1},
     "last_update_at": "2026-12-20T01:18:02Z"}
  ]
}
```

Ekip görünümünde daire satırına ek olarak:
```json
"team_people": [
  {"floor_number": 0, "floor_label": "Zemin", "apartment_number": "1", "facade": null,
   "age_group": "baby", "status": "needs_help", "status_source": "household",
   "last_update_at": "2026-12-20T01:18:00Z", "needs_assistance": false,
   "verified": true},
  {"floor_number": 0, "floor_label": "Zemin", "apartment_number": "1", "facade": null,
   "age_group": "adult", "status": "danger", "status_source": "system",
   "last_update_at": null, "needs_assistance": false, "verified": false}
]
```

Sakin görünümünde ek olarak:
```json
"my_household": [
  {"member_id": "2c256271-…", "display_name": "Anne", "age_group": "adult", "has_phone": true,
   "status": "probably_safe", "source": "neighbor", "verified": false,
   "last_update_at": "2026-12-20T01:18:05Z"},
  {"member_id": "091d951f-…", "display_name": "Baba", "age_group": "adult", "has_phone": true,
   "status": "danger", "source": "system", "verified": false}
]
```

## Yakın bina, olay bildirimi ve ekip öncelik özeti (/v1)

Uyulan ilkeler:
- **Olay bildirimi kişi hakkında değildir**; bina, kat ya da daire hakkındadır. İsim, telefon,
  sağlık bilgisi taşımaz. Yoklamadan (`check-ins`) ayrıdır.
- **Her bildirimde** kaynak (`source`), telefondaki an (`reported_at`), sunucu anı
  (`received_at`) ve doğrulama durumu (`verification`) ayrı alanlardadır.
- **Resmî bilgi gibi sunulmaz:**
  - Sakin, yönetici ya da yakındaki kullanıcının bildirimi `unverified` başlar.
  - Yalnızca yetkili ekip `confirmed` / `rejected` yapabilir. Ekibin kendi bildirimi
    `confirmed` başlar.
  - Resmî kaynak bağlı değildir: her yanıtta `official: false`.
- **Ekip özeti** isim, telefon, sağlık bilgisi, serbest not ve kişi kimliği içermez. Yanıt
  vermeyen kişi "enkazda" ya da "mahsur" diye etiketlenmez; yalnızca `no_response` ve
  otomatik, doğrulanmamış `danger` sayıları döner.
- **Konum saklanmaz.** Konum adres satırında değil, istek gövdesinde gönderilir; sunucu
  kayıtlarına düşmez.

| Uç | Kim | Ne yapar |
|---|---|---|
| `POST /v1/buildings/nearby` | Giriş yapmış herkes | Konuma yakın kayıtlı binalar, yakından uzağa (en çok 50). |
| `POST /v1/buildings/{id}/incidents` | Yönetici, sakin; ekip yalnızca olayda; binaya ≤150 m uzaktaki kullanıcı | Olay bildirimi. |
| `GET /v1/buildings/{id}/incidents?event_id=` | Yönetici, sakin; ekip yalnızca olayda | Binanın bildirimleri, yeniden eskiye. Not yalnızca bildirene ve ekibe döner. |
| `POST /v1/buildings/{id}/incidents/{incident_id}/verification` | Yalnızca ekip, olayda | `{"status": "confirmed"}` ya da `{"status": "rejected"}`. Kayıt silinmez. |
| `GET /v1/buildings/{id}/team-summary` | Yalnızca ekip, olayda | Bina öncelik özeti. |

Ekip erişimlerinin hepsi `access_logs`'a yazılır.

**Yakın bina arama** — `POST /v1/buildings/nearby`:
```json
{"latitude": 40.9839, "longitude": 29.0260, "radius_m": 300}
```
`radius_m` 50–1000, varsayılan 300. Arşivlenmiş ve konumu girilmemiş binalar listelenmez.

Yanıt:
```json
[{"id": "75ae20cb-…", "name": "Moda Apt.", "neighborhood": "Moda Mah.",
  "street": "Ferit Tek Sk.", "door_no": "12", "status": "draft", "distance_m": 100,
  "has_active_event": true, "can_report_nearby": true,
  "incidents_unverified": 0, "incidents_confirmed": 0}]
```
- `distance_m` 10 m'ye yuvarlanır.
- `status: "draft"`: binayı yönetici açtı, adres doğrulanmadı.
- `can_report_nearby`: bina 150 m içinde, yakından bildirim yapılabilir.
- `incidents_*` sayıları yalnızca ekibe döner. Kişi sayısı, kayıtlı daire sayısı gibi bilgiler
  hiç kimseye dönmez.

**Olay bildirimi** — `POST /v1/buildings/{id}/incidents`:
```json
{"id": "27c6ee24-0c4b-4d2f-a0b8-7506add7fde1", "kind": "sound_heard",
 "apartment_id": "1631b001-…", "people_count": 1, "note": "Duvara vurma sesi",
 "reported_at": "2026-12-20T13:10:40Z"}
```

| `kind` | Anlamı | `people_count` |
|---|---|---|
| `heavy_damage` | Ağır hasar | — |
| `collapse` | Kısmi / tam çökme | — |
| `sound_heard` | İçeriden ses duyuldu | İsteğe bağlı (kaç kişi) |
| `person_extracted` | Kişi çıkarıldı | İsteğe bağlı (kaç kişi; kim olduğu yazılmaz) |
| `team_on_site` | Ekip binada | — |

Alanlar:
- **`id`:** Telefonda üretilen UUID. Aynı içerikle tekrar gelirse `200` ve eski kayıt; farklı
  içerikle gelirse `409`.
- **Yer:** `floor_id`, `apartment_id` isteğe bağlı. İkisi de yoksa bina geneli. Daire verilince
  kat ondan çıkar; başka katla çelişirse `422`.
- **`note`:** En çok 280 karakter. Yalnızca bildirene ve ekibe döner; ekip özetine girmez.
- **`reported_at`:** İsteğe bağlı; gelecekte ya da 24 saatten eski olamaz.
- **`latitude` / `longitude`:** Yalnızca binayla ilişkisi olmayan kullanıcı için. Binaya
  150 m'den uzaksa `403`. Saklanmaz.
- `source` ve `verification` istemciden **alınmaz** (gönderilirse `422`); sunucu yazar:

| Bildiren | `source` | Başlangıç `verification` |
|---|---|---|
| Binanın sakini | `resident` | `unverified` |
| Binanın yöneticisi | `building_manager` | `unverified` |
| Binaya yakın kullanıcı | `nearby_user` | `unverified` |
| Ekip (aktif olayda) | `rescue_team` | `confirmed` |

Sınırlar:
- Ekip dışı kullanıcı aynı binaya saatte en çok 20 bildirim gönderebilir (`429`).
- Olay yoksa da bildirilebilir (`event_id: null`); hasar çoğu zaman olaydan önce görülür.

Yanıt `201`:
```json
{"id": "27c6ee24-…", "event_id": "f1c74c1d-…", "kind": "sound_heard",
 "floor_number": 0, "floor_label": "Zemin", "apartment_number": "2", "people_count": 1,
 "note": "Duvara vurma sesi", "source": "resident", "verification": "unverified",
 "verified_at": null, "official": false, "reported_by_me": true,
 "reported_at": "2026-12-20T13:10:40Z", "received_at": "2026-12-20T13:10:46Z"}
```

**Teyit** — `POST /v1/buildings/{id}/incidents/{incident_id}/verification`, gövde
`{"status": "confirmed"}`. Yanıt aynı biçimde; `verification: "confirmed"`, `verified_at` dolu,
`official` yine `false`. Ekibin kendi bildirimi değiştirilemez (`409`); düzeltme için yeni
bildirim gönderilir.

**Ekip öncelik özeti** — `GET /v1/buildings/{id}/team-summary`:

Öncelik kuralı (her satırda `priority` ve nedenleri `reasons`):

| `priority` | Ne zaman | `reasons` örnekleri |
|---|---|---|
| `high` | Dairede "yardım lazım" bildirimi var ya da ekibin teyit ettiği çökme / ağır hasar / ses | `needs_help`, `collapse_confirmed`, `sound_heard_confirmed` |
| `medium` | Teyit bekleyen çökme / ağır hasar / ses, ya da otomatik "tehlikede" kişi | `sound_heard_unverified`, `auto_danger` |
| `normal` | Teyit bekleyen komşu beyanı ya da yanıt yok | `pending_statements`, `no_response` |
| `low` | Hiçbiri | — |

Ek notlar:
- Reddedilen bildirim önceliği etkilemez ama listede görünür.
- `person_extracted` ve `team_on_site` önceliği değiştirmez; bilgi olarak listelenir.
- `pending_statements` iki şeyin toplamıdır:
  - Durumu yalnızca komşu beyanına dayanan kişiler.
  - Kişi belirtmeden daire için verilmiş komşu beyanları.
- Özete aktif olayın bildirimleri ve olaydan önceki 24 saatin olaysız bildirimleri girer.

Yanıt (kısaltılmış):
```json
{
  "event": {"id": "f1c74c1d-…", "kind": "earthquake", "trigger_source": "manual",
            "is_simulated": false, "status": "active", "started_at": "2026-12-20T13:00:00Z",
            "closed_at": null},
  "generated_at": "2026-12-20T13:20:00Z",
  "danger_after_minutes": 15,
  "totals": {"people": 4, "needs_help": 1, "danger": 3, "no_response": 0,
             "pending_statements": 1, "incidents_unverified": 1, "incidents_confirmed": 1,
             "incidents_rejected": 0},
  "building": {"priority": "low", "reasons": [], "incidents": []},
  "floors": [
    {"priority": "high", "reasons": ["collapse_confirmed"], "floor_number": 1,
     "floor_label": null,
     "incidents": [{"id": "b7e6991e-…", "kind": "collapse", "source": "resident",
                    "verification": "confirmed", "people_count": null,
                    "reported_at": "2026-12-20T13:10:46Z"}]}
  ],
  "apartments": [
    {"priority": "high", "reasons": ["needs_help", "auto_danger"], "floor_number": 0,
     "floor_label": "Zemin", "apartment_number": "1", "facade": null, "registered": true,
     "people": 3, "needs_help": 1, "danger": 2, "no_response": 0, "safe": 0,
     "probably_safe": 0, "not_in_building": 0, "pending_statements": 0, "incidents": []},
    {"priority": "medium", "reasons": ["sound_heard_unverified", "pending_statements"],
     "floor_number": 0, "floor_label": "Zemin", "apartment_number": "2", "facade": null,
     "registered": false, "people": 0, "needs_help": 0, "danger": 0, "no_response": 0,
     "safe": 0, "probably_safe": 0, "not_in_building": 0, "pending_statements": 1,
     "incidents": [{"id": "27c6ee24-…", "kind": "sound_heard", "source": "resident",
                    "verification": "unverified", "people_count": 1,
                    "reported_at": "2026-12-20T13:10:40Z"}]}
  ]
}
```

Bölümler:
- **`building`:** Kat ya da daire belirtilmemiş bildirimler.
- **`floors`:** Yalnızca kat düzeyinde bildirimi olan katlar.
- **`apartments`:** Tüm daireler, öncelik sırasıyla.

## Yoklama bildirimi ve dış sağlayıcılar (/v1)

**Gerçek durum:** Deprem verisi akışı **bağlı değildir**. Push için FCM gönderici yazıldı
(`BK_PUSH_PROVIDER=fcm`) ama varsayılan `none`dur: Firebase anahtarı verilmeden hiçbir şey
gönderilmez ve sonuç `not_configured` kaydedilir. Kurulum: `docs/push.md`; tasarım:
`docs/architecture.md`.

| Uç | Kim | Ne yapar |
|---|---|---|
| `PUT /v1/me/push-token` | Giriş yapmış herkes (sakin cihazı dahil) | Bu telefonun FCM belirtecini kaydeder / günceller. Gövde: `{"token": "…", "platform": "android"}`. Yanıt: `{"registered": true, "platform": "android", "push_configured": false}`; belirteç geri dönmez. Aynı belirteç başka hesapla gelirse kayıt o hesaba geçer. |
| `DELETE /v1/me/push-token` | Giriş yapmış herkes | Gövde `{"token": "…"}`. Yalnızca kendi belirtecini siler; her durumda `204`. |
| `GET /v1/system/integrations` | Giriş yapmış herkes | Deprem akışı ve push'un gerçek durumu. Arayüz "bağlı değil" bilgisini buradan almalı. |
| `GET /v1/buildings/{id}/events/{event_id}/notifications` | Binanın yöneticisi | Olayın bildirim denemeleri ve sonuçları. |
| `POST /v1/dev/buildings/{id}/simulated-trigger` | Binanın yöneticisi; **yalnızca** `BK_ENV=development` + `BK_DEV_AUTH=1` | Resmî tetiklemeyi simüle eder. Diğer ortamlarda uç hiç yoktur (404). |

**Olay başlatma yanıtı** — `POST /v1/buildings/{id}/events`, `201`:
```json
{"id": "71ce1897-…", "kind": "earthquake", "trigger_source": "manual", "is_simulated": false,
 "status": "active", "started_at": "2026-12-20T13:20:07Z", "closed_at": null,
 "notification": {
   "id": "6e2a8b35-…", "channel": "push", "template": "rollcall_started_v1",
   "provider": "none", "status": "not_configured", "recipient_count": 0, "user_count": 3,
   "delivered_count": 0, "failed_count": 0,
   "error": "Push sağlayıcısı yapılandırılmamış; bildirim gönderilmedi.",
   "attempted_at": "2026-12-20T13:20:07Z"}}
```
- `user_count`: binada hesabı olan, hanesinden ayrılmamış sakin sayısı. Hesapsız bebek /
  çocuk sayılmaz; onlar için hane yöneticisi bildirir.
- `recipient_count`: bu sakinlerin etkin (kayıtlı, devre dışı olmayan) cihaz sayısı; bildirim
  bunlara gider. Bir kişinin birden fazla telefonu olabilir.
- `status` değerleri:
  - `not_configured`: sağlayıcı yok, hiçbir şey gönderilmedi. Şu anki durum budur.
  - `no_recipients`: binada hesabı olan sakin yok; ya da sağlayıcı yapılandırılmış ama hiçbir
    sakinin kayıtlı cihazı yok (`error` bunu söyler).
  - `dev_logged`: geliştirmede konsola yazıldı, telefona gitmedi.
  - `sent` / `partial`: FCM sonucu (hepsi / bir kısmı iletildi). Yalnızca `fcm` ile üretilir.
  - `failed`: sağlayıcı hata verdi. `error` yalnızca hata kodlarını ve sayılarını içerir
    (örn. `UNREGISTERED×1, UNAVAILABLE×2`), belirteç içermez.
- FCM belirtecin geçersiz olduğunu söylerse (`UNREGISTERED`, `SENDER_ID_MISMATCH`, geçersiz
  biçim) o cihaz devre dışı bırakılır; telefon belirteci yeniden bildirince tekrar etkinleşir.
- **Bildirim gönderilemese de olay açılır ve açık kalır.** Otomatik yeniden deneme yoktur.

**Bildirim metni** (telefona gidecek içerik; kişisel veri yok):
```json
{"title": "Yoklama başladı",
 "body": "Binanızda yoklama açıldı. Güvende misiniz? Durumunuzu uygulamadan bildirin.",
 "data": {"type": "rollcall_started", "template": "rollcall_started_v1",
          "event_id": "71ce1897-…", "building_id": "…", "kind": "earthquake"}}
```
- Tatbikatta başlık "Tatbikat: yoklama başladı" olur.
- İsim, adres, bina adı, daire numarası, sağlık bilgisi yazılmaz.
- Telefon `event_id` ile yoklama ekranını açar; ayrıntıyı giriş yapmış kullanıcı olarak çeker.

**Yinelenen tetikleme:**
- Binada aktif olay varken elle başlatma `409` döner ve bildirim tekrar gitmez.
- Dış kimlikli tetiklemede (`external_ref`, ör. deprem kimliği) aynı kimlik aynı binada ikinci
  olay açmaz; olay kapatılmış olsa bile. Var olan olay döner, `notification: null`.
- Aynı anda gelen iki istek veritabanı indeksleriyle engellenir.

**Entegrasyon durumu** — `GET /v1/system/integrations`:
```json
{"quake_feed": {"provider": "none", "status": "not_connected",
                "note": "Gerçek deprem verisi akışı bağlı değil; olay yalnızca elle başlatılır."},
 "push": {"provider": "none", "status": "not_configured",
          "note": "Push sağlayıcısı yapılandırılmamış; telefonlara bildirim gitmez."}}
```
`BK_PUSH_PROVIDER=log` iken push durumu `dev_log_only`, `fcm` iken `configured` olur.
`configured` yalnızca anahtarın yüklendiğini söyler; teslim her olayda ayrıca kaydedilir.

**Simüle tetikleme** (yalnızca geliştirme) — `POST /v1/dev/buildings/{id}/simulated-trigger`:
```json
{"kind": "earthquake", "external_ref": "sim-2026-001"}
```
- İlk çağrı `201`: `trigger_source: "simulated_official"`, `is_simulated: true` ve `notification`
  döner.
- Aynı `external_ref` ile tekrar çağrı `200`: aynı olay döner, `notification: null`.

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

## Planlanan (uygulanmadı)

- **Resmî deprem akışı** (AFAD / Kandilli): `QuakeFeed` istemcisi, arka plan okuma, etkilenen
  bina seçimi, `trigger_source: "official_feed"` + `external_ref`. Gereksinimler:
  `docs/architecture.md`.
- **Push:** arka planda gönderim ve sınırlı yeniden deneme; iOS (APNs).
- **Hane üyesi sağlık bilgisi ve onayı:** tablo var (`consents`), uç nokta yok.
- **Olay bildirimi teyit geçmişi** (`incident_verifications`): şu an yalnızca son karar satırda,
  önceki kararlar `access_logs`'ta.
- **Canlı yayın:** WebSocket yalnızca eski prototip uçlarında; `/v1` için yok.
