# Mimari

Flutter istemci `mobile/`, HTTP API `backend/`, bağımsız karar ve öncelik kuralları `algorithm/` altında tutulur.

## Veri ilkeleri

- Kişi yanıt vermediyse durum "yanıt yok/teyit gerekli" olarak kalır; enkaz altında olduğu sonucu çıkarılmaz.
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

## Deprem algılama

Gerçek bir deprem kaynağı (AFAD vb.) bağlı değildir. Resmi bildirim yalnızca demo ucu
`POST /demo/quake` ile simüle edilir; yoklama elle, tatbikatla, telefon sarsıntısıyla ya da
doğrulanmış hasar bildirimiyle başlar. Arayüz bunu gerçek algılama gibi göstermemelidir.
