# Kimlik doğrulama ve yetkilendirme

Kod: `backend/app/auth/`, uç noktalar: `backend/app/api/auth_v1.py`, testler: `backend/tests/test_auth.py`.

- **Kimlik doğrulama**: "Sen kimsin?" sorusunun cevabıdır. Giriş ve belirteç bu işi yapar.
- **Yetkilendirme**: "Bu binanın bu verisine erişebilir misin?" sorusunun cevabıdır. Rol ve binayla ilişki bu işi yapar.

## Roller ve giriş yolları

| Rol | Nasıl girer | Saklanan |
|---|---|---|
| Sakin (`resident`) | Şifresiz. Uygulama ilk açılışta `POST /v1/auth/device` çağırır. E-posta, telefon ya da şifre istenmez. | Rastgele cihaz kimliği ve oturum. Kişisel veri saklanmaz. |
| Bina yöneticisi (`building_manager`) | E-posta + şifre: `POST /v1/auth/register`, `POST /v1/auth/login` | E-posta ve şifrenin **scrypt özeti**. Düz şifre hiçbir yerde tutulmaz. |
| Kurtarma ekibi (`rescue_team`) | E-posta + şifre: `POST /v1/auth/login`. Hesap uygulamadan **açılamaz**; yalnızca sunucuyu yöneten kişi komut satırından açar (aşağıda). | Yönetici ile aynı |

Ortak uç noktalar:
- `POST /v1/auth/refresh`: yeni erişim belirteci verir.
- `POST /v1/auth/logout`: oturumu kapatır.
- `GET /v1/auth/me`: kişinin kendi bilgisini döndürür.

### Belirteçler
- **Erişim belirteci**
  - Varsayılan ömrü 30 dakikadır ve imzalıdır.
  - Her istekte `Authorization: Bearer <belirteç>` başlığıyla gönderilir.
  - Sunucu her istekte şunları denetler: imza, süre, oturumun kapatılmamış olması, kullanıcının aktif olması.
  - Çıkış yapılınca belirteç **hemen** geçersiz olur.
- **Yenileme belirteci**
  - Ömrü yönetici ve ekip için 30 gündür. Sakin cihazında 365 gündür ve kullanıldıkça uzar.
  - Veritabanında yalnızca SHA-256 özeti saklanır.
  - Her kullanımda yenisiyle değiştirilir. Eski belirteç yeniden gelirse çalınmış sayılır ve oturum kapatılır.
- **Kaba kuvvet koruması**
  - 5 hatalı şifre denemesi, hesabı 15 dakika kilitler.
  - Hata iletisi geneldir: "e-posta ya da şifre hatalı". Böylece hesabın var olup olmadığı belli olmaz.
- **Şifre kuralı**: 8 ile 128 karakter arası. Flutter'daki doğrulama ile aynıdır.

### Ekip / yönetici hesabı açma (komut satırı)
Önce `backend` klasörüne geçin:
```powershell
cd backend
```
Sonra hesabı açın (şifre ekrana yazılmadan sorulur):
```powershell
..\.venv\Scripts\python -m app.auth.cli create-user --role rescue_team --email ekip@ornek.test --name "Ekip 1"
```

### Geliştirici girişi (yalnızca demo için)
`POST /v1/auth/dev/login`, gövdesi `{"role": "resident" | "building_manager" | "rescue_team"}`. Şifresiz giriş yapar.

- **İki şart birlikte gerekir**: `BK_ENV=development` **ve** `BK_DEV_AUTH=1`.
- Bu şartlar yoksa uç nokta uygulamaya hiç eklenmez (404 döner). Fonksiyon içinde de ayrıca denetlenir.
- `BK_ENV=production` iken `BK_DEV_AUTH=1` ise sunucu başlamaz.

## Bina düzeyinde erişim

Rol tek başına yetki vermez. Yetki, kişinin **o binayla ilişkisinden** doğar (`app/auth/policy.py`):

| İlişki | Nasıl belirlenir |
|---|---|
| Yönetici | `buildings.manager_user_id` bu kullanıcı **ve** rolü `building_manager` |
| Sakin | Binadaki bir hanenin üyesi ve hâlâ ayrılmamış (`household_members.left_at` boş) |
| Ekip | Rolü `rescue_team` **ve** binada aktif bir olay var. Her erişim `access_logs` tablosuna yazılır. |

Ek adres (`addresses`) eklemek hiçbir ilişki oluşturmaz.

### Erişim tablosu (`ACCESS_RULES`)
Tablodaki kısaltmalar:
- **olayda**: yalnızca binada aktif olay varken izin verilir.
- **kayıtlı**: erişim kaydı tutulur.
- **—**: erişim yok (403).

| İşlem | Yönetici (yalnızca kendi binası) | Sakin (yalnızca kendi binası) | Ekip |
|---|---|---|---|
| Bina bilgisi görme | Tam yönetim görünümü | Kayıt durumu | olayda, kayıtlı, ekip görünümü |
| Bina / kat / daire düzenleme | ✔ | — | — |
| Daire kodu üretme / yenileme | ✔ (kayıtlı) | — | — |
| Olay / tatbikat başlatma, kapatma | ✔ (kayıtlı) | — | — |
| Durum ekranı (yoklama özeti) | Yalnızca kayıt durumu (kişi yok) | Kendi hanesi tam, komşular isimsiz | olayda, kayıtlı, ekip görünümü |
| Yoklama bildirimi | — | olayda | olayda, kayıtlı |
| Komşu beyanı ("muhtemelen güvende") | — | olayda | — |
| Ekip öncelik özeti / devir | — | — | olayda, kayıtlı |
| Olay bildirimi (hasar, çökme, ses...) | ✔ | ✔ | olayda, kayıtlı |
| Olay bildirimlerini listeleme | ✔ | ✔ | olayda, kayıtlı |
| Olay bildirimini teyit / ret | — | — | olayda, kayıtlı |
| Erişim kaydını görme | ✔ | — | — |

Binayla ilişkisi olmayan kullanıcı yalnızca iki şey yapabilir:
- Yakın bina araması (`POST /v1/buildings/nearby`, giriş gerekir; konum saklanmaz).
- Binaya en çok 150 m uzaktaysa olay bildirimi (`source: "nearby_user"`, teyitsiz, saatte en çok
  20). Bildirim listesini göremez. Ekip bu yolu kullanamaz: olay yoksa binaya hiç giremez.

Bina dışı ve kişinin kendisine ait veriye yalnızca sahibi erişir: adresler, aktif konum, onaylar, `/v1/auth/me`.

Hane düzeyinde iki kural var:
- Hane verisi, isimler dahil, yalnızca o hanenin üyelerine açıktır (`require_household_member`).
- Üye eklemek, hesapsız çocuğu bildirmek ve onun adına onay vermek yalnızca **hane yöneticisinin** işidir (`require_household_manager`).

Bina yöneticisi ve ekip bu yollardan hane verisine giremez.

Uç noktalar bu tabloyu şöyle kullanır:
```python
def uc(building_id: str, grant: Grant = Depends(building_permission(Action.BUILDING_EDIT))): ...
```
Dönen `grant.view`, verinin hangi süzgeçten geçeceğini söyler.

### Ekip görünümü süzgeci (`TeamPersonView`)
Ekibe dönen kişi satırında **yalnızca** şu alanlar bulunur:
- kat ve daire
- cephe
- yaş grubu
- durum ve durumun kaynağı
- son güncelleme zamanı
- `needs_assistance` (evet / hayır)

İsim, telefon, e-posta, iletişim bilgisi, sağlık ayrıntısı ve kullanıcı kimliği bu listede yoktur. Gelse bile atılır. Ekip uç noktaları kişi verisini yalnızca `team_view()` fonksiyonundan geçirerek döndürür.

Ek kurallar:
- `needs_assistance` yalnızca sağlık onayı verilmişse doğru olabilir. Hangi hastalık ya da cihaz olduğu gösterilmez.
- "Yanıt yok" (`no_response`) kaydedilmez. Süre dolunca yoklama ekranı kişiyi otomatik `danger` (kaynak `system`, doğrulanmamış) gösterir; bu da kaydedilmez ve bildirim gelince kalkar.

## Ortam değişkenleri

| Değişken | Varsayılan | Üretimde |
|---|---|---|
| `BK_ENV` | `development` | `production` |
| `BK_SECRET_KEY` | `degistir-beni` | **Zorunlu**, en az 32 karakter, rastgele. Değişirse oturumlar ve daire kodları geçersiz olur. |
| `DATABASE_URL` | `sqlite:///data/binakarti.db` | Postgres adresi |
| `BK_ACCESS_TOKEN_MINUTES` | 30 | |
| `BK_REFRESH_TOKEN_DAYS` | 30 | |
| `BK_DEVICE_SESSION_DAYS` | 365 | |
| `BK_MANAGER_SIGNUP` | 1 | İsteğe bağlı 0 |
| `BK_DEV_AUTH` | 0 | **0 olmalı** |
| `BK_CORS_ORIGINS` | `*` | **Açık liste olmalı** (web paneli varsa onun adresi) |
| `BK_DEMO` | 1 (üretimde 0) | **0 olmalı** |
| `BK_MAGIC_LINK_MODE` | `console` | `console` olamaz |

Sunucu başlamadan önce yeni tablolar kurulmalıdır:
```powershell
.\.venv\Scripts\alembic -c backend/alembic.ini upgrade head
```

## Entegrasyon sınırı ve varsayımlar

- **Google / Apple ile giriş: bağlı değil.**
  - Flutter'daki düğmeler yalnızca demo içindir.
  - Bağlanırsa doğru yol şudur: uygulama, sağlayıcıdan aldığı **ID token**'ı sunucuya gönderir. Sunucu bu belirteci sağlayıcının açık anahtarlarıyla doğrular (imza, `aud`, `iss`, süre). Sonra kendi belirtecini verir.
  - Kullanıcı `auth_method` için yeni bir değer alır. `auth_subject` alanında sağlayıcının `sub` değeri saklanır.
  - Sunucu, uygulamanın "giriş yaptı" demesine asla güvenmez.
- **Firebase kullanılmıyor.**
  - Flutter tarafındaki "Firebase sonra eklenecek" yorumları geçersizdir.
  - Uygulama bu API'ye bağlanmalıdır (`/v1/auth/...`).
  - Belirteçler telefonda güvenli depoda tutulmalıdır (ör. `flutter_secure_storage`).
  - Bu adımda Flutter koduna dokunulmadı.
- **Henüz yok**:
  - e-posta doğrulama
  - şifre sıfırlama
  - SMS
  - iki aşamalı doğrulama

  Şifresini unutan yönetici için şimdilik yol şudur: sunucuyu yöneten kişi hesabı komut satırından yeniden açar.
- **Sakin cihazı kaybolursa hesap da kaybolur.**
  - Yeni cihaz yeni hesap demektir; hane yöneticisi kişiyi haneye yeniden ekler.
  - Bu, telefon numarası istememenin bilinçli bedelidir.
- **Eski prototip kimliği hâlâ var.**
  - Eski uç noktalar (`/devices/register`, `/auth/magic-link`, `X-Device-Token`) eski `proto_` tablolarına hizmet eder.
  - Bina ve yoklama uç noktaları yeni modele taşınınca kaldırılacaklar.
  - Eski ekip görünümü isim döndürmez, ama sağlık ihtiyacını tür olarak gösterir. Yenisi `TeamPersonView` ile değiştirilecek.
- **HTTPS zorunludur.** Belirteçler başlıkta gider; üretimde sunucu yalnızca HTTPS ile yayınlanmalıdır.
