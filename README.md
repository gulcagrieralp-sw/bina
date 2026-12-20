# Bina Kartı

Bina Kartı, deprem öncesi toplanan bina ve hane bilgilerini; deprem sonrası yoklama yanıtları ve doğrulanabilir bildirimlerle birleştirerek arama kurtarma ekiplerinin değerlendirmesine sunan bir MVP'dir.

## MVP önceliği

12 saatlik geliştirme süresi için önce Android'de gösterilebilir temel akış hedeflenir: rol seçimi, yönetici/sakin/ekip giriş ekranları, bina ve daire kaydı, sakin yoklaması, yön/cephe bazlı olası konum bilgisi ve ekip görünümü. Kullanıcıdan oda krokisi çizmesi beklenmez. Konum; kat, daire ve sakin tarafından seçilen yön/cephe (ör. bahçeye bakan, yola bakan, kuzey/doğu) ile kaydedilir.

Kişi yanıt vermedi diye sistem enkaz altında olduğunu varsaymaz. Her bilgi kaynağı ve son güncelleme ayrı gösterilir; olası konum kesin konum olarak sunulmaz. Komşu bildirimi yardımcı bir ihbar olarak alınır, doğrulama durumu görünür biçimde belirtilir.

## Yapı

- `mobile/`: Flutter Android istemcisi
- `backend/`: FastAPI servisleri
- `algorithm/`: bildirimleri birleştirme ve öncelik sıralama kuralları
- `docs/`: mimari, veri ve API notları
- `data/`: yerel geliştirme verileri (gerçek kişisel veri koymayın)
- `shared/fixtures/`: sentetik ortak örnek veriler

## Başlangıç

Mobil istemci manifesti ve Android platform dosyaları hazırdır. Flutter SDK gereklidir. Android lisansları henüz kabul edilmediyse Android derlemesi veya cihazda çalıştırma öncesinde `flutter doctor --android-licenses` komutunu kullanıcı çalıştırıp lisansları inceleyerek kabul etmelidir.

### Backend (FastAPI)

Backend Firebase kullanmaz: FastAPI + SQLAlchemy + Alembic. Yerelde veritabanı SQLite dosyasıdır
(`data/binakarti.db`); aynı kod Postgres ile de çalışır (`DATABASE_URL`). Ayrıntı:
`docs/architecture.md`.

#### Yerelde başlatma (Windows, repo kökünden)

1. Sanal ortam ve paketler (Python 3.12):
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Ayar dosyası. `.env` git'e girmez; gerçek sır repoya yazılmaz:
   ```powershell
   copy .env.example .env
   .\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Çıkan değeri `.env` içindeki `BK_SECRET_KEY=` satırına yazın.
3. Veritabanı tablolarını kurun (migration'lar `0001`–`0005`). Kod güncellendikçe tekrar
   çalıştırın; zaten güncelse bir şey yapmaz:
   ```powershell
   .\.venv\Scripts\alembic -c backend\alembic.ini upgrade head
   ```
4. Sunucuyu başlatın:
   ```powershell
   .\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
   ```
5. Kontrol ve API belgesi:
   - Sağlık: http://localhost:8000/health
   - Etkileşimli API belgesi (Swagger): http://localhost:8000/docs
   - Uç noktaların yazılı sözleşmesi ve örnek JSON'lar: `docs/api.md`

Telefon ya da emülatör:
- Android emülatörü sunucuya `http://10.0.2.2:8000` ile ulaşır (uygulamanın varsayılanı).
- Aynı Wi-Fi'deki telefon laptopun IP adresiyle bağlanır: `http://LAPTOP-IP:8000`.

Demo kolaylıkları yalnızca geliştirmede açılır:
- `BK_DEV_AUTH=1` → şifresiz demo girişi ve simüle tetikleme. Yalnızca `BK_ENV=development`
  iken çalışır.
- `BK_DEMO=1` → eski prototip demo uçları. İlk açılışta sentetik `data/seed.json` yüklenir.
- `BK_ENV=production` iken bunlar açıksa sunucu başlamaz.

Ekip hesabı uygulamadan açılamaz; komut satırından açılır:
```powershell
cd backend; ..\.venv\Scripts\python -m app.auth.cli create-user --role rescue_team --email ekip@ornek.test
```

Testler (algoritma + API):
```powershell
.\.venv\Scripts\python -m pytest -q
```

#### Backend'de ne var, ne yok

Uygulanmış ve testli (`/v1`; ayrıntı `docs/api.md`):
- **Kimlik:** sakin şifresiz cihaz kaydı, yönetici e-posta + şifre (scrypt), ekip hesabı
  komut satırından, belirteç yenileme ve kilitleme. Bina bazında yetki (`docs/auth.md`).
- **Bina:** bina, kat, daire (katta farklı daire sayısı), daire kodu (yalnızca özeti saklanır).
- **Hane:** daire koduyla katılma, hane üyeleri (telefonsuz bebek / çocuk dahil), ek adres ve
  aktif konum.
- **Yoklama:**
  - Olayı yönetici elle başlatır.
  - Kişi kendisi ya da hanesi adına güvende / yardım lazım / binada değil bildirir.
  - Komşu beyanı ayrı tutulur ve doğrulanmamış görünür.
  - Geçmiş korunur.
  - "Yanıt yok" ve süre dolunca otomatik "tehlikede" ekranda hesaplanır, kaydedilmez.
- **Olay bildirimi ve ekip:** yakın bina arama; ağır hasar / çökme / ses / kişi çıkarıldı / ekip
  binada bildirimi; ekip teyidi; isim, telefon ve sağlık bilgisi içermeyen ekip öncelik özeti.
- **Yoklama bildirimi servis sınırı:**
  - Olay açılınca bildirim denenir ve sonucu kaydedilir.
  - Aynı tetikleme ikinci kez olay açmaz.
  - Sağlayıcıların gerçek durumu `GET /v1/system/integrations` ile okunur.
- **Demo akışı uçtan uca sunucuya bağlı** (adımlar: `docs/demo.md`): yönetici binayı GPS
  konumuyla kurar, kodlar sunucuda üretilir; sakin kodla ve adıyla katılır; yönetici "Demo
  deprem" başlatır (simülasyon, gerçek algılama değil); sakinin telefonu birkaç saniye içinde
  alarm çalar ve afet moduna geçer; "Güvendeyim" / "Tehlikedeyim · yardım lazım" isteğe bağlı
  konumla sunucuya gider; yönetici gerçek harita (OpenStreetMap) üzerinde isimsiz ısı haritası
  görür (`GET /v1/buildings/{id}/roll-call/map`).
- **Komşu yardım haritası:** yakındaki herkes (binaya kayıtlı olmasa da) olay sırasında 1 km
  içinde "yardım lazım" diyenlerin yerini ve katını görür; isim, not, daire numarası yok
  (`POST /v1/help-map/nearby`).
- **Telefona sesli yoklama bildirimi (FCM):** cihaz belirteci kaydı (`PUT /v1/me/push-token`),
  FCM HTTP v1 gönderici (`BK_PUSH_PROVIDER=fcm`), Android'de alarm sesli bildirim kanalı ve
  bildirime dokununca deprem modu ekranı. **Firebase projesi ve anahtarı henüz yok**; kurulana
  kadar telefona uzaktan bildirim gitmez. Kurulum: `docs/push.md`.

Uygulanmamış (bağlıymış gibi gösterilmemeli):
- **Gerçek deprem algılama:** AFAD / Kandilli akışı yok. Olay yalnızca elle (ya da geliştirmede
  simüle) başlar.
- **Push bildirimi:** Kod hazır ama Firebase projesi yapılandırılmadı; varsayılan sağlayıcı
  `none` ve her deneme `not_configured` kaydedilir. Gerçek Firebase ile uçtan uca henüz
  denenmedi. iOS, arka planda gönderim ve yeniden deneme yok.
- **Diğer:** sağlık bilgisi ve onay uçları, toplanma alanları, canlı yayının (WebSocket) yeni
  `/v1` uçlarına bağlanması.
- **Eski prototip uçları:** `/v1` olmayan yollar (ör. `/buildings/{id}/state`, `/demo/*`) eski
  prototipten taşınan, ayrı `proto_` tablolarını kullanan geçici uçlardır. Yeni uçlarla veri
  paylaşmazlar.

| Klasör | İçerik |
|---|---|
| `backend/app/api/` | Uç noktalar; `*_v1.py` yeni API, diğerleri eski prototip |
| `backend/app/alerts/` | Olay tetikleme servisi, bildirim metni, deprem akışı / push sağlayıcı arayüzleri |
| `backend/app/auth/` | Kimlik doğrulama, bina erişim kuralları, ekip görünümü süzgeci (bkz. `docs/auth.md`) |
| `backend/app/models/` | Yeni veri modeli (Alembic ile kurulur); `tables.py` eski prototip tabloları (geçici) |
| `backend/app/schemas/` | İstek / yanıt şemaları (Pydantic); `v1.py`, `rollcall_v1.py`, `incidents_v1.py` |
| `backend/app/services/` | Eski prototipin iş kuralları |
| `backend/app/db/`, `backend/app/core/` | Taban, bağlantı, daire kodu özeti; ayarlar, saat, seed |
| `backend/migrations/` | Alembic migration'ları (bkz. `docs/database.md`) |
| `algorithm/engine/` | A–G algoritmaları (tetikleme, birleştirme, öncelik…); `config.py` eşikleri |

## Kapsam notu

Bu prototip profesyonel arama kurtarma kararlarının yerine geçmez. Yalnızca kayıtlı ve bildirilen bilgileri, belirsizliğiyle birlikte ekiplerin incelemesine sunar.

## Ekran akışı durumu

1. Rol seçimi — hazır.
2. Bina yöneticisi giriş/kayıt — sunucuya bağlı (`/v1/auth/register`, `/v1/auth/login`); sunucuya ulaşılamazsa çevrimdışı demo seçeneği sunulur. Karşılama ekranı sunucu bağlantı durumunu gösterir. Başarılı giriş 3. ekrana ilerler.
3. Bina oluşturma — arayüz ve form doğrulaması hazır; bina bilgileri kaydedilmez, harita düğmesi örnek etkileşimdir.
4. Daire oluşturma — katlara otomatik dağıtım, daire kodu üretme/kopyalama ve yön/cephe düzenleme hazır. Veriler bellekte tutulur.
5. Hane yönetimi — daire seçimi, sakin ekleme/listeleme/silme ve sayaçlar hazır. Veriler bellekte tutulur.

Bu ekranlar henüz sunucuya bağlı değildir (backend'de karşılık gelen `/v1` uçları hazır); uygulama kapanınca daire, katılım kodu ve sakin kayıtları kaybolur.

6. Yönetici paneli — Ekran 5 tamamlanınca bina adı, daireler ve sakinler bellekte aktarılır. Sayaçlar gerçek oturum verisinden hesaplanır; Hane ve sakin yönetimi ile Katılım kodları araçları aynı veriyi gösterir.

7. Sakin ana sayfası — Bina Sakini rolüne bağlandı. Bu gece konumu, hazırlık halkası ve 6 aylık kontrol mevcut. Bina/hane örnekleri sentetiktir ve yönetici kurulum verisine bağlı değildir. Yoklama ve Binalarım ekranlarına geçiş çalışır; profil ve bildirim modülleri yer tutucudur.

8. Sakin yoklama — “Durumumu bildir” CTA’sı ve alt menüdeki Yoklama buraya açılır. Güvendeyim, yardıma ihtiyacım var ve binada değilim seçenekleri ile isteğe bağlı yardım açıklaması bulunur. Bildirim yalnızca ekranda demo olarak tutulur; API/çevrimdışı kuyruk bağlantısı yoktur.

9. Binalarım — sunucuya bağlı: bağlı olunan haneler `GET /v1/me/households` ile listelenir, katılım kodu `POST /v1/join` ile sunucuda doğrulanır. Sunucuya ulaşılamazsa örnek kart "örnek" etiketiyle gösterilir ve kod girilemez. "Deprem yoklaması bildirimi" kartı telefonun bildirim durumunu dürüstçe gösterir; "Sesi dene" yalnızca yerel bir deneme bildirimidir (sunucudan gelmez).

Karşılama ekranındaki "Dairenin kodu" alanı da kodu sunucuda doğrular; yanlış ya da süresi dolmuş kodda sunucunun mesajı gösterilir. Sunucuya ulaşılamazsa kod doğrulanmadan örnek verilerle demo akışına geçilir ve bu açıkça söylenir.



## Mobil uygulamayı çalıştırma

Flutter SDK kurulduktan sonra uygulamayı analiz edip başlatın:

```powershell
Set-Location mobile
flutter pub get
flutter analyze
flutter run
```

Android emülatörü veya USB hata ayıklaması açık bir Android cihaz gerekir.


#   b i n a  
 