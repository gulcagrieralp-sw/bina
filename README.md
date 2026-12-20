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

Backend Firebase kullanmaz: FastAPI + SQLAlchemy. Demoda veritabanı laptoptaki SQLite dosyasıdır
(`data/binakarti.db`), bulutta aynı kod Postgres ile çalışır (`DATABASE_URL`). Ayrıntı:
`docs/architecture.md`. Tüm komutlar repo kökünden çalıştırılır:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\alembic -c backend\alembic.ini upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

API belgesi: http://localhost:8000/docs. Telefon aynı ağdaysa laptopun IP adresiyle bağlanır
(`http://LAPTOP-IP:8000`). İlk açılışta veritabanı boşsa sentetik `data/seed.json` yüklenir;
`POST /demo/reset` demoyu baştan başlatır. Gerçek sırları repoya eklemeyin.

Kimlik: `/v1/auth` (bkz. `docs/auth.md`). Demo için şifresiz giriş istenirse `.env` içinde
`BK_DEV_AUTH=1` yapın (yalnızca `BK_ENV=development` iken çalışır). Ekip hesabı açmak:

```powershell
cd backend; ..\.venv\Scripts\python -m app.auth.cli create-user --role rescue_team --email ekip@ornek.test
```

Testler (algoritma + API):

```powershell
.\.venv\Scripts\python -m pytest -q
```

| Klasör | İçerik |
|---|---|
| `backend/app/api/` | Uç noktalar (router'lar) ve WebSocket |
| `backend/app/services/` | İş kuralları: bina, hane, yoklama, görünürlük |
| `backend/app/models/` | Yeni veri modeli (Alembic ile kurulur); `tables.py` eski prototip tabloları (geçici) |
| `backend/app/auth/` | Kimlik doğrulama, roller, bina erişim kuralları, ekip görünümü süzgeci (bkz. `docs/auth.md`) |
| `backend/app/db/` | Taban, bağlantı, daire kodu özeti |
| `backend/migrations/` | Alembic migration'ları (bkz. `docs/database.md`) |
| `backend/app/schemas/requests.py` | Gelen isteklerin doğrulaması (Pydantic) |
| `backend/app/core/` | Ayarlar, veritabanı bağlantısı, güvenlik, saat, seed |
| `algorithm/engine/` | A–G algoritmaları (tetikleme, birleştirme, öncelik…); `config.py` eşikleri |
| `algorithm/models/domain.py` | Algoritmanın ortak tipleri (durumlar, roller) |

## Kapsam notu

Bu prototip profesyonel arama kurtarma kararlarının yerine geçmez. Yalnızca kayıtlı ve bildirilen bilgileri, belirsizliğiyle birlikte ekiplerin incelemesine sunar.

## Ekran akışı durumu

1. Rol seçimi — hazır.
2. Bina yöneticisi giriş/kayıt — arayüz ve form doğrulaması hazır; Firebase kimlik doğrulaması bağlı değil. UI testi için geçerli form 3. ekrana ilerler.
3. Bina oluşturma — arayüz ve form doğrulaması hazır; bina bilgileri kaydedilmez, harita düğmesi örnek etkileşimdir.
4. Daire oluşturma — katlara otomatik dağıtım, daire kodu üretme/kopyalama ve yön/cephe düzenleme hazır. Veriler bellekte tutulur.
5. Hane yönetimi — daire seçimi, sakin ekleme/listeleme/silme ve sayaçlar hazır. Veriler bellekte tutulur.

Firebase/Firestore bağlantısı yoktur; uygulama kapanınca daire, katılım kodu ve sakin kayıtları kaybolur.

6. Yönetici paneli — Ekran 5 tamamlanınca bina adı, daireler ve sakinler bellekte aktarılır. Sayaçlar gerçek oturum verisinden hesaplanır; Hane ve sakin yönetimi ile Katılım kodları araçları aynı veriyi gösterir.

7. Sakin ana sayfası — Bina Sakini rolüne bağlandı. Bu gece konumu, hazırlık halkası ve 6 aylık kontrol mevcut. Bina/hane örnekleri sentetiktir ve yönetici kurulum verisine bağlı değildir. Yoklama ve Binalarım ekranlarına geçiş çalışır; profil ve bildirim modülleri yer tutucudur.

8. Sakin yoklama — “Durumumu bildir” CTA’sı ve alt menüdeki Yoklama buraya açılır. Güvendeyim, yardıma ihtiyacım var ve binada değilim seçenekleri ile isteğe bağlı yardım açıklaması bulunur. Bildirim yalnızca ekranda demo olarak tutulur; API/çevrimdışı kuyruk bağlantısı yoktur.

9. Binalarım — alt menüden açılır; örnek bina/daire kartı ve katılım kodu girme arayüzü bulunur. Kod doğrulaması ve bina verisi bağlantısı henüz yoktur.



## Mobil uygulamayı çalıştırma

Flutter SDK kurulduktan sonra uygulamayı analiz edip başlatın:

```powershell
Set-Location mobile
flutter pub get
flutter analyze
flutter run
```

Android emülatörü veya USB hata ayıklaması açık bir Android cihaz gerekir.


