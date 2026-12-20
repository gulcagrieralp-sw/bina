# Yoklama bildirimi (telefon sesli uyarı) — kurulum

Bir binada yoklama başlayınca (yönetici başlatır ya da geliştirmede simüle edilir) sunucu,
binadaki sakinlerin kayıtlı telefonlarına **Firebase Cloud Messaging (FCM)** ile bildirim
gönderir. Telefon kendi alarm sesiyle öter. Bildirime dokununca deprem modu (durum bildirme)
ekranı açılır.

**Bu, deprem algılama değildir.** Gerçek deprem verisi (AFAD / Kandilli) bağlı değil; bildirim
yalnızca bir olay açılınca gider.

## Ne uygulandı, ne uygulanmadı

| Parça | Durum |
|---|---|
| Sunucu: cihaz belirteci kaydı (`PUT` / `DELETE /v1/me/push-token`, `push_devices` tablosu) | Uygulandı |
| Sunucu: FCM HTTP v1 gönderici (`backend/app/alerts/fcm.py`, `BK_PUSH_PROVIDER=fcm`) | Uygulandı; ağa çıkmayan testlerle doğrulandı |
| Sunucu: geçersiz belirteci devre dışı bırakma | Uygulandı |
| Android: sesli bildirim kanalı (`rollcall_alarm`, alarm ses türü, kendi ses dosyamız) | Uygulandı; emülatörde denendi |
| Android: izin isteme, FCM belirtecini sunucuya bildirme, uygulama açıkken bildirim gösterme | Uygulandı; gerçek Firebase projesiyle **henüz denenmedi** |
| Android: bildirime dokununca deprem modu ekranı | Uygulandı. O ekrandaki yanıtlar **henüz sunucuya gitmez** (yoklama ekranı bağlanmadı) |
| Gerçek Firebase projesi ve anahtarlar | **Yok.** Takımın oluşturması gerekir (aşağıda) |
| iOS | Yok (APNs anahtarı ve iOS ayarları gerekir) |
| Arka planda gönderim / yeniden deneme | Yok. Gönderim olay başlatma isteğinin içinde yapılır (cihaz başına en çok 10 sn, 8 paralel). Başarısız gönderim kaydedilir, tekrar denenmez |

Firebase yapılandırılmadan derlenen uygulama bunu Binalarım ekranında açıkça yazar:
"Uzaktan bildirim yapılandırılmadı: deprem yoklaması telefona bildirim olarak gelmez." "Sesi
dene" düğmesi yalnızca telefonda **yerel** bir deneme bildirimi gösterir; sunucudan gelmez.

## 1. Firebase projesi (bir kez, takımdan biri)

1. <https://console.firebase.google.com> → **Proje ekle**. Google Analytics gerekmez.
2. Proje sayfasında **Android uygulaması ekle**:
   - Paket adı: `com.example.bina_karti` (uygulama kimliği değişirse burası da değişmeli).
   - `google-services.json` dosyasını indir. **Repoya koyma** (`.gitignore`'da). Uygulama bu
     dosyayı doğrudan kullanmaz; içindeki dört değeri aşağıda alacağız.
3. **Proje ayarları → Hizmet hesapları → Yeni özel anahtar oluştur.** İnen JSON dosyası sunucu
   anahtarıdır; bununla projenin adına bildirim gönderilir.
   - Repo içindeki `secrets/` klasörüne koyabilirsin (`.gitignore`'da) ya da repo dışına.
   - Kimseyle mesajla paylaşma, GitHub'a yükleme. Sızarsa konsoldan anahtarı sil, yenisini oluştur.
4. "Firebase Cloud Messaging API (V1)" yeni projelerde açıktır. Gönderimde `403` /
   `PERMISSION_DENIED` görülürse Google Cloud konsolunda bu API'yi aç.

## 2. Sunucu (bu bilgisayar)

`.env` dosyasına:

```
BK_PUSH_PROVIDER=fcm
BK_FCM_CREDENTIALS_FILE=C:\Users\...\binam\secrets\bina-karti-firebase-adminsdk.json
```

- Dosya yoksa, JSON bozuksa ya da servis hesabı anahtarı değilse sunucu **başlamaz** ve nedeni
  yazar. Böylece yapılandırılmamış push bağlıymış gibi görünmez.
- Durumu görmek için: `GET /v1/system/integrations` → `push.status: "configured"`.
- Her olayın gönderim sonucu: `GET /v1/buildings/{id}/events/{event_id}/notifications`
  (`recipient_count` = hedeflenen cihaz, `user_count` = binadaki hesaplı sakin,
  `delivered_count`, `failed_count`, `error` yalnızca hata kodları, örn. `UNREGISTERED×1`).

## 3. Mobil uygulama (APK)

`mobile/firebase.env.example.json` dosyasını `mobile/firebase.env.json` olarak kopyala (repoya
girmez) ve `google-services.json` içinden doldur:

| `firebase.env.json` | `google-services.json` içinde |
|---|---|
| `FB_PROJECT_ID` | `project_info.project_id` |
| `FB_SENDER_ID` | `project_info.project_number` |
| `FB_APP_ID` | `client[0].client_info.mobilesdk_app_id` |
| `FB_API_KEY` | `client[0].api_key[0].current_key` |

Bu dört değer gizli anahtar değildir (her APK'nın içinde bulunur), ama yine de repoya
koymuyoruz; proje değişince herkes kendi dosyasını kullanır.

Derleme (laptopun ağdaki IP adresiyle):

```
cd mobile
C:\dev\flutter\bin\flutter build apk --debug --dart-define=API_URL=http://192.168.1.246:8000 --dart-define-from-file=firebase.env.json
```

APK: `mobile/build/app/outputs/flutter-apk/app-debug.apk`.

## 4. Deneme

1. Telefonda uygulamayı aç, bildirim iznine **İzin ver** de.
2. Daire koduyla katıl. Binalarım ekranında "Bildirimler açık: yoklama başlayınca telefon
   sesli uyarır." yazmalı.
3. Yönetici olayı başlatır (`POST /v1/buildings/{id}/events`, `/docs` sayfasından da olur).
4. Telefon kilitliyken bile öter; bildirime dokununca deprem modu ekranı açılır.

Telefon ötmezse:
- Binalarım kartındaki durum metnine bak (izin yok / belirteç alınamadı / sunucuya iletilemedi).
- Olayın gönderim sonucuna bak (`.../notifications`). `no_recipients` + "kayıtlı bildirim cihazı
  yok" → telefon belirteci sunucuya ulaşmamış.
- Telefonun "Rahatsız etmeyin" modu, bildirim kanalının sesi ya da pil tasarrufu kapatmış
  olabilir. Kanal adı: **Deprem yoklaması**.
- Emülatörde FCM için Google Play hizmetli bir sistem görüntüsü gerekir.

## Güvenlik ve gizlilik

- Bildirim içeriğinde ad, adres, bina adı, daire, sağlık bilgisi yoktur
  (`backend/app/alerts/messages.py`). Kilit ekranında görünmesi bu yüzden sorun değildir.
- Cihaz belirteci hiçbir API yanıtına, gönderim kaydına ve günlüğe yazılmaz.
- Telefonda başka hesap açılırsa belirteç yeni hesaba geçer; eski hesaba bildirim gitmez.
- Kullanıcı silinirse cihaz kayıtları da silinir.
