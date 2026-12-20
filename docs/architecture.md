# Mimari

Flutter istemci `mobile/`, HTTP API `backend/`, bağımsız karar ve öncelik kuralları `algorithm/` altında tutulur.

## Veri ilkeleri

- Kişi yanıt vermediyse durum önce "yanıt yok"tur; `BK_ROLLCALL_DANGER_MINUTES` dakika sonra hâlâ bilgi yoksa ekranda otomatik "tehlikede" (doğrulanmamış, kaynak: sistem) gösterilir. Bu kaydedilmez, enkaz iddiası taşımaz ve kişi bildirim yapınca kalkar.
- Konum bilgisi kat, daire ve beyan edilen oda yönü/cephe ile yaklaşık olarak ifade edilir; kesin koordinat iddiası yoktur.
- Sakin, komşu ve ekip bildirimlerinin kaynağı ile doğrulama durumu ayrı alanlardır.
- Prototip ve örneklerde yalnızca sentetik veri kullanılır.

## Sunucu kararı (20 Aralık 2026)

Backend **FastAPI** ile yazılır; Firebase/Firestore kullanılmaz. Nedenler: algoritmalar ve
testleri hazır, rol bazlı gizlilik sunucuda uygulanmalı, Cloud Functions ücretli plan ister.
Firebase ileride yalnızca bildirim (FCM) için kullanılabilir.

- Demo: laptop sunucu olur, SQLite dosyası, telefonlar aynı Wi-Fi/hotspot üzerinden bağlanır.
- Bulut: aynı kod Postgres ile (`DATABASE_URL`); HTTPS ve WebSocket destekli tek bir sunucu
  örneği (canlı yayın bellek içinde tutulduğu için şimdilik tek örnek).
- Mobil uygulama veriyi Firestore yerine bu API'den alır ve gönderir.

## Kimlik ve yetki

Ayrıntı: `docs/auth.md`. Kısaca: sakin şifresiz cihaz kaydıyla, yönetici e-posta + şifreyle
(scrypt özeti) girer; ekip hesabını yalnızca sunucu yöneticisi açar. Yetki rolden değil kişinin
binayla ilişkisinden doğar (yönettiği bina / oturduğu bina / aktif olaydaki bina). Ekibe dönen
kişi verisi `TeamPersonView` süzgecinden geçer (isim, telefon, sağlık ayrıntısı yok). Google /
Apple girişi bağlı değildir; bağlanırsa ID token sunucuda doğrulanır. Üretimde (`BK_ENV=production`)
demo ve geliştirici girişi açıkken sunucu başlamaz.

## Backend katmanları

| Katman | Yer | Görev |
|---|---|---|
| Uç noktalar | `backend/app/api/*_v1.py` | İstek doğrulama (Pydantic), yetki bağımlılığı, yanıt süzme |
| Yetki | `backend/app/auth/policy.py` | Kim hangi binada ne yapabilir (`ACCESS_RULES`), ekip erişim kaydı |
| Olay tetikleme | `backend/app/alerts/service.py` | Olayı açar, yinelenen tetiklemeyi engeller, bildirimi dener ve kaydeder |
| Dış sağlayıcılar | `backend/app/alerts/providers.py`, `fcm.py` | Deprem akışı (bağlı değil) ve push arayüzleri; FCM HTTP v1 gönderici |
| Veri | `backend/app/models/`, `backend/migrations/` | SQLAlchemy modelleri, Alembic migration'ları (`docs/database.md`) |
| Eski prototip | `backend/app/api/*.py` (v1 olmayan), `app/services/`, `app/models/tables.py` | Ayrı `proto_` tabloları; yeni modele taşınınca kalkacak |

## Olay tetikleme ve yoklama bildirimi

Olay hangi yoldan tetiklenirse tetiklensin tek giriş noktası
`app/alerts/service.py: trigger_rollcall()` fonksiyonudur:

```
tetikleyici ──► trigger_rollcall(bina, tür, kaynak, external_ref)
 (yönetici elle | geliştirme simülasyonu | ileride resmî akış)
                   │
                   ├─ yineleme kontrolü ──► var olan olay döner, bildirim tekrar gitmez
                   │
                   ├─ events: yeni olay (status=active)
                   │
                   └─ dispatch_rollcall ──► sakinlerin push_devices belirteçleri
                                           ──► PushProvider.send(belirteçler, mesaj)
                                           └─► notification_dispatches (sonuç kaydı)
```

Şu an çalışan tetikleyiciler:
- **Elle:** `POST /v1/buildings/{id}/events`, binanın yöneticisi. `trigger_source: "manual"`.
- **Simülasyon:** `POST /v1/dev/buildings/{id}/simulated-trigger`. Yalnızca geliştirmede;
  `simulated_official`, `is_simulated: true`.

**Yinelenen tetikleme kontrolü:**
- Aynı binada aynı kaynak ve aynı dış kimlikle (`external_ref`, ör. resmî deprem kimliği) olay
  zaten varsa (açık ya da kapalı) yeni olay açılmaz.
- Binada aktif olay varsa yeni olay açılmaz; var olan döner. Elle başlatmada bu `409` olur.
- Her iki durumda bildirim **tekrar gönderilmez**.
- Aynı anda gelen iki istek veritabanı indeksleriyle engellenir (`uq_events_one_active_per_building`,
  `uq_events_building_trigger_ref`).

**Bildirim gönderilemezse:**
- Olay yine açılır ve açık kalır. Sakin uygulamayı açınca yoklamayı görür.
- Her deneme `notification_dispatches` tablosuna yazılır: sağlayıcı, durum, alıcı / iletilen /
  başarısız sayıları, kısa hata. Sağlayıcı hata fırlatırsa durum `failed` olur; hata metnine
  yalnızca hata türü yazılır (belirteç ya da ayrıntı değil).
- Yönetici sonucu `GET /v1/buildings/{id}/events/{event_id}/notifications` ile görür.
- **Otomatik yeniden deneme yoktur.**

**Bildirim metni** (`app/alerts/messages.py`) kişiyi durumunu bildirmeye çağırır ve kişisel
veri içermez:
- Başlık: "Yoklama başladı" (tatbikatta "Tatbikat: yoklama başladı").
- Gövde: "Binanızda yoklama açıldı. Güvende misiniz? Durumunuzu uygulamadan bildirin."
- Veri: `type`, `template`, `event_id`, `building_id`, `kind`. İsim, adres, bina adı, daire
  numarası ve sağlık bilgisi yoktur; telefon ayrıntıyı giriş yaptıktan sonra API'den çeker.

## Dış sağlayıcılar

Deprem akışı bağlı değildir. Push için FCM gönderici vardır ama Firebase anahtarı verilmeden
kapalıdır. Durum `GET /v1/system/integrations` ile okunur; arayüz bağlantı bilgisini buradan
almalıdır.

| Ayar | Değerler | Durum |
|---|---|---|
| `BK_QUAKE_FEED` | `none` | Deprem akışı bağlı değil (`not_connected`) |
| `BK_PUSH_PROVIDER` | `none` (varsayılan), `log` (yalnızca development), `fcm` | `not_configured` / `dev_log_only` / `configured`. `log` telefona göndermez, konsola yazar. `fcm` için `BK_FCM_CREDENTIALS_FILE` gerekir. |

`afad`, `kandilli` gibi henüz yazılmamış bir ad girilirse sunucu "henüz uygulanmadı" hatasıyla
başlamaz. `fcm` seçilip servis hesabı anahtarı verilmezse ya da anahtar geçersizse sunucu yine
başlamaz. Böylece yapılandırılmamış sağlayıcı bağlıymış gibi çalışamaz.

### Gerçek deprem akışı için gerekenler (uygulanmadı)

1. `QuakeFeed` arayüzünü uygulayan istemci (`fetch_recent(since)` → `QuakeReport` listesi).
   Kaynağın kullanım koşulları ve erişim izni ekipçe kontrol edilmeli.
2. Akışı düzenli okuyan arka plan görevi (örn. 30 sn). Uvicorn birden fazla işlemle
   çalışıyorsa tek bir örnekte koşmalı.
3. Depremden etkilenen binaları seçme kuralı: büyüklük, derinlik ve uzaklık eşikleri. Bu bir
   ürün / uzman kararıdır; kod henüz eşik içermez.
4. Her etkilenen bina için `trigger_rollcall(kaynak="official_feed",
   external_ref=<deprem kimliği>)`. Aynı depremin tekrar okunması yeni olay açmaz.
5. Kullanıcıya dürüst metin: resmî akış depremi **olduktan sonra**, genellikle dakikalar
   içinde bildirir. Erken uyarı sistemi değildir.

### Push bildirimi (FCM)

Kurulum ve deneme adımları: `docs/push.md`.

Uygulanan:
1. Cihaz belirteci kaydı: `push_devices` tablosu (0006) ve `PUT` / `DELETE /v1/me/push-token`.
   Belirteç düz metin saklanır, çünkü gönderim için gerekir; hiçbir yanıtta ve günlükte
   görünmez. Geçersiz belirteç silinmez, devre dışı bırakılır.
2. `FcmPush` (`app/alerts/fcm.py`): servis hesabıyla erişim belirteci (`google-auth`), FCM HTTP v1
   ile cihaz başına istek (8 paralel, 10 sn zaman aşımı), Android'de yüksek öncelik +
   `rollcall_alarm` kanalı ve sesi. Sonuç `sent` / `partial` / `failed` olarak kaydedilir.
3. Flutter (`mobile/lib/push/push_service.dart`): bildirim izni, alarm sesli kanal, belirteci
   sunucuya bildirme, uygulama açıkken bildirimi gösterme, dokununca deprem modu ekranı.

Uygulanmayan:
- Gönderim olay başlatma isteğinin içinde yapılır; arka plan kuyruğu ve yeniden deneme yok.
  Bina ölçeğinde (onlarca cihaz) birkaç saniyedir; çok binalı resmî akış eklenince arka plana
  alınmalı.
- iOS (APNs anahtarı, kritik uyarı izni).
- Gerçek Firebase projesiyle uçtan uca deneme (proje ve anahtar takımda yok).

## Deprem algılama

Gerçek bir deprem kaynağı bağlı değildir. Yeni API'de olay elle (yönetici) ya da yalnızca
geliştirmede simüle tetiklemeyle başlar. Eski prototipte ayrıca demo ucu `POST /demo/quake`
vardır; bu da simülasyondur. Arayüz bunu gerçek algılama gibi göstermemelidir.
