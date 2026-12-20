# Veri modeli ve eksikler

## Paylaşılan veri modeli

> Bu bölüm başlangıçtaki **taslak** sözleşmedir. Gerçekte uygulanan tablolar aşağıda
> "Yeni veritabanı katmanı" bölümündedir.

Aşağıdaki alanlar MVP veri sözleşmesinin başlangıç taslağıdır. Kimlik alanları için UUID, zaman damgaları için UTC ve ISO 8601 kullanılması önerilir.

| Varlık | Alanlar | Not |
| --- | --- | --- |
| `Building` | `id`, `name`, `address`, `latitude`, `longitude`, `floor_count`, `apartment_count` | Koordinat nullable olabilir; adresle birlikte manuel veya harita kaynağından gelebilir. |
| `Apartment` | `id`, `building_id`, `floor_number`, `apartment_number`, `join_code_hash` | Kat/daire numarası bina içinde benzersiz olmalı. Kat numaralandırması (zemin/bodrum) netleşmeli. Katılım kodunun kendisi değil özeti saklanmalı; kodun süresi ve yenilenmesi tanımlanmalı. |
| `Household` | `id`, `apartment_id`, `manager_user_id` | `manager_user_id` için kullanıcı hesabı varlığı henüz listede yok. Bir dairede birden fazla hane hesabı olup olamayacağı belirlenmeli. |
| `Resident` | `id`, `household_id`, `name`, `contact_info` | İsim/iletişim kişisel veridir. İletişim alanı erişimi sınırlandırılmalı; çocuk/bağımlı kişi için hesap sahibinin kim olacağı belirlenmeli. |
| `Room` | `id`, `resident_id`, `room_type`, `facade_direction`, `window_view` | Oda krokisi gerektirmez. Bir kişi için birden fazla oda/kayıt mümkün olabilir. Uyku odası, bulunma ihtimali ve cephe ifadesi tanımlanmalı. |
| `CheckIn` | `id`, `resident_id`, `status`, `timestamp`, `source` | Öneri: `status` için `safe`, `need_help`, `not_in_building`, `no_response`; sonuncusu kişi yanıtı değil sistem durumu olarak modellenebilir. Değişmez kayıt geçmişi tutulmalı. |
| `AssemblyPoint` | `id`, `name`, `address`, `latitude`, `longitude`, `source`, `is_verified` | Kaynağın kim/kurum olduğunu ve doğrulama zamanını da tutmak yararlı olur. |
| `AssemblyArrival` | `id`, `resident_id`, `assembly_point_id`, `reported_at`, `verification_type`, `status` | GPS yakınlığı ile manuel beyan ayrı doğrulama türleri olmalı; GPS, kişinin orada olduğunu kesin kanıtlamaz. |
| `IncidentReport` | `id`, `building_id`, `report_type`, `description`, `latitude`, `longitude`, `source`, `verification_status`, `created_at` | İhbarı yapan kullanıcı/rol, güncelleme zamanı ve doğrulayan ekip/kullanıcı alanları eksik. Silmek yerine durum değişiklik geçmişi önerilir. |

## İlişki özeti

- Bir `Building` çok sayıda `Apartment` içerir.
- Bir `Apartment` bir veya daha çok `Household` içerebilir (ürün kararı gerekir).
- Bir `Household` bir veya daha çok `Resident` içerir.
- Bir `Resident` için bir veya daha çok `Room`, `CheckIn` ve `AssemblyArrival` kaydı olabilir.
- Bir `AssemblyPoint` birden çok varış kaydına bağlanabilir.
- Bir `Building` birden çok `IncidentReport` alabilir.

## Şemada tamamlanması gereken ortak konular

1. **Kullanıcı ve yetki modeli:** `User` tablosu yok; `manager_user_id` ve rol tabanlı yönetici/sakin/kurtarma girişi bunu gerektiriyor. Asgari alanlar: `id`, `auth_subject` veya güvenli kimlik bilgisi referansı, `role`, `created_at`, `is_active`. Parola düz metin tutulmamalı; MVP'de harici demo yetkilendirmesi kullanılıyorsa bu açıkça belgelenmeli.
2. **Veri yaşam döngüsü:** oluşturulma/güncellenme zamanı, pasife alma/silme yaklaşımı ve saklama süresi tanımlanmalı.
3. **Doğrulama izi:** bildirim kaynağı, doğrulama durumu, doğrulayan, doğrulama zamanı ve durum geçmişi ayrıştırılmalı. Komşu bildirimi kendiliğinden doğrulanmış sayılmamalı.
4. **Kısıtlar:** dış anahtarlar, bina içi daire numarası benzersizliği, koordinat aralıkları, enum değerleri ve gerekli alanların nullable olup olmadığı tanımlanmalı.
5. **Gizlilik:** `contact_info` için erişim sınırı, açık rıza/yetki, minimum veri ve saklama/silme kuralları tasarlanmalı. Demo verileri sentetik kalmalı.
6. **Yoklama anlamı:** “yanıt yok” bir sakin cevabı değildir; zaman aşımı/yanıt alınamadı durumu olmalı ve enkazda olma sonucu çıkarmamalı.

## Eski prototip tabloları (`proto_` önekli, geçici)

Eski çalışan backend'den taşınan tablolar `backend/app/models/tables.py` içindedir. Veritabanında
`proto_` önekiyle (`proto_buildings`, `proto_reports`...) durur, `/v1` olmayan eski uçlar
kullanır ve yeni tablolarla veri paylaşmaz. Taslak varlıklarla eşleşmesi:

| Hedef varlık | Koddaki tablo | Fark / yapılacak |
|---|---|---|
| `Building` | `buildings` | `apartment_count` saklanmaz, dairelerden sayılır. Kat başına daire sayısı serbesttir (her daire kendi `floor` değerini taşır). |
| `Apartment` | `units` | Daire etiketi şu an kat + cepheden üretilir ("3K"); kapı numarası (`apartment_number`) eklenecek. Katılım kodu düz metin tutuluyor; özetine (hash) geçilecek. |
| `Household` | `units` (bir daire = bir hane), `responsible_person_id` | Dairede birden fazla hane kararı bekliyor. |
| `Resident` | `persons` + `person_units` | İsim isteğe bağlı. `contact_info` alanı yok; eklenirse ekip özetinde varsayılan olarak gösterilmeyecek. Telefonsuz kişi (`has_phone=false`) hane sorumlusu üzerinden eklenir. |
| `Room` | `rooms` + `persons.night_room_id` | Oda daireye aittir, kişiye değil. Mobil oda krokisi istemediği için yön/cephe alanına sadeleştirilecek. |
| `CheckIn` | `reports` | Kim hakkında (`subject_person_id`) ve kim bildirdi (`reporter_role`: self / household / neighbor / team / outside) ayrıdır. Komşunun "güvende" bildirimi en fazla `probably_safe` olur. Hiç kayıt yoksa durum `no_news` = yanıt yok, tehlike anlamına gelmez. |
| `IncidentReport` | `external_reports` | Kaynak (`source`) sunucuda belirlenir; doğrulama kuralları `algorithm/engine/external.py`. |
| `AssemblyPoint`, `AssemblyArrival` | — | Henüz yok (sonraki aşama). |
| Kullanıcı | `devices` (sakin), `accounts` (yönetici / ekip) | Sakin şifresizdir: cihaz anahtarı + daire kodu. Yönetici e-posta bağlantısıyla girer (demoda konsola yazılır). |

Bu eşleşmedeki eksiklerin çoğu yeni modelde giderildi (daire numarası, kodun özeti, ek adres
ile aktif konumun ayrılması, komşu beyanı, olay bildirimi doğrulama izi). Toplanma alanları
yeni modelde de yoktur.

## Yeni veritabanı katmanı (SQLAlchemy + Alembic)

Yeni model `backend/app/models/` altındadır ve tabloları **Alembic** migration'ları kurar
(`backend/migrations/versions/`):

| Migration | Ne ekler |
|---|---|
| `0001` | Bina, kat, daire, hane, üye, kullanıcı, adres, aktif konum, onay, olay, yoklama |
| `0002` | Kimlik: şifre özeti, kilitleme, oturumlar, erişim kaydı |
| `0003` | `check_ins.apartment_id` (daire için komşu beyanı) |
| `0004` | `incident_reports` (olay bildirimi) |
| `0005` | `events.external_ref`, `notification_dispatches` (yoklama bildirimi kaydı) |
| `0006` | `push_devices` (telefon bildirim belirteci), `notification_dispatches.user_count` |
| `0007` | `check_ins.latitude` / `longitude` / `location_accuracy_m` (isteğe bağlı konum) |

Uygulama: `alembic -c backend/alembic.ini upgrade head` (bkz. README). Eski prototip tabloları
(`app/models/tables.py`) `proto_` öneklidir, hâlâ `create_all` ile kurulur ve uç noktalar yeni
modele taşınınca kaldırılacaktır. İki grup aynı veritabanında çakışmadan durur.

| Tablo | İçerik ve kurallar |
|---|---|
| `users` | `role` (resident / building_manager / rescue_team), `auth_method` (device_key / email_link / password). Sakin: `auth_subject` zorunlu, e-posta yok. Yönetici/ekip: e-posta zorunlu; şifreli girişte `password_hash` (yalnızca `scrypt$...` özeti) zorunlu. `failed_login_count`, `locked_until`: kaba kuvvet kilidi. `email` ve `auth_subject` benzersiz. (0002) |
| `auth_sessions` | Oturum: `kind` (device / password / dev), yenileme belirtecinin SHA-256 özeti (`token_hash`, benzersiz), bir önceki özet (yeniden kullanım tespiti), `expires_at`, `revoked_at`. Kullanıcı silinirse silinir. (0002) |
| `access_logs` | Ekip / yönetici bina erişim kaydı: kim, hangi bina, hangi işlem, ne zaman. Kişisel veri yok; bina ya da kullanıcı silinse de kalır (SET NULL). (0002) |
| `buildings` | Adres alanları, `address_key`, koordinat (ikisi birlikte ya da hiç; aralık denetimi), `status` (draft / verified / archived), `manager_user_id` (RESTRICT). Doğrulanmış adres tekildir (kısmi benzersiz indeks). Kat ve daire sayısı saklanmaz, sayılır. |
| `floors` | `floor_number` (0 = zemin, eksi = bodrum, −10…200), `label`. Binada kat numarası benzersiz. |
| `apartments` | `apartment_number` (bina içinde benzersiz), `position` (katta benzersiz, ≥1), `facade`, `window_view`, `join_code_hash` (64 karakter HMAC özeti, benzersiz; kodun kendisi saklanmaz). `(floor_id, building_id)` bileşik dış anahtarı: daire yalnızca kendi binasının katına bağlanır. **Kat başına daire sayısı serbest.** |
| `households` | `apartment_id`; dairede birden fazla hane olabilir. 6 aylık kontrol alanları. |
| `household_members` | `role` (manager / member / dependent), `age_group`, `has_phone`, `user_id` **isteğe bağlı**: yalnızca `dependent` (bebek, çocuk, telefonsuz) hesapsız olabilir; `managed_by_member_id` onu kimin yönettiğini tutar. Aynı hesap bir hanede bir kez. |
| `addresses` | Ek adres (iş, okul, aile...). Binaya bağlanabilir ama **sakinlik oluşturmaz**. Kişide etiket benzersiz. |
| `active_locations` | Kişi başına tek "şu an neredeyim" kaydı; ek adresten ayrı. `home` → hane, `saved_address` → adres, `away`/`unknown` → ikisi de boş. |
| `consents` | `kind` (privacy_notice, health_data, location, contact_sharing, push_notifications), `policy_version`, `granted_at`, `revoked_at` (silinmez, geçmiş kalır). Konu ya hesap ya hesapsız üye, tam olarak biri; hesapsız üye için `granted_by_user_id` = hane yöneticisi. |
| `events` | `kind` (earthquake / drill), `trigger_source` (manual, device_shake, damage_reports, simulated_official, official_feed), `is_simulated` (simulated_official ise zorunlu). Binada aynı anda tek aktif olay; kapalıysa `closed_at` dolu. `external_ref` (0005): dış tetikleyicinin kimliği (ör. resmî deprem kimliği); `(building_id, trigger_source, external_ref)` benzersiz, aynı tetikleme ikinci olay açamaz. Elle başlatmada boş. |
| `check_ins` | İstemci UUID'si, `subject_member_id` (kim hakkında) ve `reporter_user_id` + `reporter_role` (kim bildirdi) ayrı. `reported_status`: safe / probably_safe / needs_help / not_in_building. `safe` yalnızca self, household ya da rescue_team'den gelebilir; komşu en fazla `probably_safe` (komşu beyanı). "Yanıt yok" ve otomatik "tehlikede" saklanan durumlar değildir: yoklama ekranında hesaplanır (süre dolunca `danger`, kaynak `system`, doğrulanmamış) ve kişinin cevabı gibi yazılmaz. `apartment_id` (0003): bildirimin ait olduğu daire; komşu beyanı kişi belirtmeden yalnızca daire için olabilir. |
| `incident_reports` | (0004) Bina olay bildirimi; yoklamadan ayrı. Ayrıntı aşağıda. |
| `notification_dispatches` | (0005) Yoklama bildirimi gönderim denemesi. Ayrıntı aşağıda. |
| `push_devices` | (0006) Telefonun FCM belirteci: `user_id` (CASCADE), `token` (benzersiz), `platform`, `last_seen_at`, `disabled_at`. Ayrıntı aşağıda. |

Ortak kurallar:

- Kimlikler UUID v4 metni (`String(36)`).
- Enum'lar metin + `CHECK` kısıtı (Postgres native enum yok; yeni değer = yeni migration).
- `created_at` / `updated_at` her tabloda `NOT NULL`, uygulama UTC yazar; saat dilimsiz zaman
  reddedilir. Veritabanı `now()` varsayılanı bilerek yok.
- Dış anahtarlar: bina → kat → daire → hane → üye zinciri `CASCADE`; bina yöneticisi `RESTRICT`;
  bildiren/başlatan kullanıcı `SET NULL` (kayıt kalır).
- Kısıt adları sabit kurala göre üretilir (`ck_<tablo>_<ad>`, `uq_...`, `fk_...`, `ix_...`).

### Olay bildirimi modeli kararları (`incident_reports`, 0004)

- **Ayrı tablo.** Ağır hasar, çökme, ses duyuldu, kişi çıkarıldı ve ekip binada kişi hakkında
  değil, bina / kat / daire hakkındadır. Bu yüzden `check_ins`'e eklenmedi. Tabloda isim,
  telefon, sağlık alanı ve kişi kimliği (`subject_member_id`) yoktur.
- **Türler** (`kind`): `heavy_damage` (ağır hasar), `collapse` (çökme), `sound_heard` (ses
  duyuldu), `person_extracted` (kişi çıkarıldı), `team_on_site` (ekip binada). Yeni tür = yeni
  migration.
- **Yer:** `floor_id` ve `apartment_id` isteğe bağlı. İkisi de boşsa bina geneli. Daire
  verilince kat dairenin katından yazılır; çelişirse uygulama reddeder.
- **`people_count`:** yalnızca `sound_heard` ve `person_extracted` için (1–500). Kim olduğu
  yazılmaz.
- **Kaynak, zaman, doğrulama ayrı alanlarda:**
  - `source`: `resident`, `building_manager`, `nearby_user`, `rescue_team`. Resmî kaynak (AFAD
    vb.) bağlı olmadığı için enum'da yoktur; eklenince yeni migration gerekir.
  - `reporter_user_id`: bildiren (kullanıcı silinirse `SET NULL`, kayıt kalır). Yanıtlarda
    dönmez; yalnızca `reported_by_me`.
  - `reported_at` (telefondaki an) ve `received_at` (sunucu anı).
  - `verification`: `unverified` / `confirmed` / `rejected`, `verified_by_user_id`,
    `verified_at`.
- **Kısıtlar:**
  - `verified_at_set`: teyitsiz kayıtta `verified_at` boş, teyitli/reddedilmişte dolu.
  - `team_reports_confirmed`: ekip kaynağı her zaman `confirmed`.
  - Ekip dışı kaynağın bildirimi `unverified` başlar; yalnızca yetkili ekip değiştirir
    (uygulama kuralı). Reddedilen kayıt **silinmez**.
- **Olay bağlantısı:** `event_id` bildirim anındaki aktif olaydır, olay yoksa boş. Hasar, olay
  başlamadan da bildirilebilir. Ekip özetine olaydan önceki 24 saatin olaysız bildirimleri de
  girer.
- **Tekrar gönderim:** `id` telefonda üretilen UUID'dir; aynı bildirim iki kez sayılmaz.
- **Konum saklanmaz:** Yakındaki kullanıcının gönderdiği konum yalnızca mesafe denetimi için
  kullanılır, hiçbir tabloya yazılmaz.
- **Bilinen sınır:** Teyit kararı aynı satırda güncellenir; önceki karar (ör. önce teyit, sonra
  ret) satırda kalmaz, yalnızca `access_logs`'ta kim ne zaman teyit/ret işlemi yaptı görünür.
  Ayrıntılı karar geçmişi gerekirse ayrı bir `incident_verifications` tablosu eklenmeli.

### Yoklama bildirimi kaydı kararları (`notification_dispatches`, 0005)

- **Her olay başlangıcında bir satır** yazılır; bildirim gönderilemese de. Olay ile bildirim
  ayrıdır: gönderim başarısız olsa da olay açık kalır.
- **Alanlar:** `event_id`, `channel` (şimdilik `push`), `template` (`rollcall_started_v1`),
  `provider` (`none` / `log` / `fcm`), `status`, `recipient_count` (hedeflenen cihaz),
  `user_count` (0006; binadaki hesaplı sakin), `delivered_count`,
  `failed_count`, `error` (en çok 200 karakter, yalnızca hata türü), `attempted_at`.
- **`status`:**
  - `not_configured`: sağlayıcı yok; hiçbir şey gönderilmedi. Şu anki varsayılan durum budur.
  - `no_recipients`: binada hesabı olan sakin yok.
  - `dev_logged`: yalnızca geliştirme, konsola yazıldı, telefona gitmedi.
  - `sent` / `partial` / `failed`: FCM sonuçları. `failed` sağlayıcı hata verdiğinde de yazılır.
- **Kişisel veri saklanmaz:** alıcı listesi, kullanıcı kimlikleri, cihaz belirteçleri ve
  mesaj metni yazılmaz; yalnızca sayılar. Metin `template` adıyla koddan bulunur.
- **Kısıt** `counts_valid`: sayılar negatif olamaz, iletilen + başarısız ≤ alıcı.
- **Yineleme:** Yinelenen tetikleme yeni olay açmadığı için yeni satır da yazılmaz.
- **Bilinen sınır:** Yeniden deneme yok; her olayda tek deneme.

### Cihaz belirteci kararları (`push_devices`, 0006)

- **Belirteç düz metin saklanır:** FCM'ye göndermek için gerçek değer gerekir (özet yetmez).
  Hiçbir API yanıtında, gönderim kaydında ve günlükte yer almaz.
- **Belirteç benzersiz:** Aynı telefonda başka hesap açılırsa satır yeni hesaba geçer; eski
  hesaba bildirim gitmez.
- **Geçersiz belirteç silinmez, `disabled_at` dolar:** FCM `UNREGISTERED` vb. derse bir daha
  kullanılmaz; telefon aynı belirteci yeniden bildirirse etkinleşir.
- **Kullanıcı silinince** cihaz kayıtları da silinir (`ON DELETE CASCADE`).

## Migration'ı uygulama

Bağlantı adresi `DATABASE_URL` ortam değişkeninden ya da repo kökündeki `.env` dosyasından okunur;
boşsa `sqlite:///data/binakarti.db`. Komutlar repo kökünden çalıştırılır:

```powershell
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\alembic -c backend\alembic.ini upgrade head     # tabloları kur / güncelle
.\.venv\Scripts\alembic -c backend\alembic.ini current          # hangi sürümde?
.\.venv\Scripts\alembic -c backend\alembic.ini downgrade -1     # son adımı geri al
```

PostgreSQL (dağıtım):

```powershell
.\.venv\Scripts\python -m pip install "psycopg[binary]"
$env:DATABASE_URL = "postgresql+psycopg://KULLANICI:SIFRE@SUNUCU:5432/VERITABANI"
.\.venv\Scripts\alembic -c backend\alembic.ini upgrade head
```

Veritabanına bağlanmadan Postgres SQL'ini görmek için: `alembic -c backend\alembic.ini upgrade head --sql`.
Başka bir veritabanında tek seferlik denemek için: `-x db_url=sqlite:///data/deneme.db`.

Model değişince yeni migration:

```powershell
.\.venv\Scripts\alembic -c backend\alembic.ini revision --autogenerate -m "kisa aciklama"
.\.venv\Scripts\alembic -c backend\alembic.ini check            # model ile şema aynı mı?
```

Üretilen dosya gözden geçirilmeden uygulanmaz (autogenerate her şeyi yakalamaz; ör. CHECK
kısıtı değişiklikleri). Migration dosyaları uygulama koduna (`app.*`) bağlı olmamalıdır.
