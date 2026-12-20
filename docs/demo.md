# Demo akışı: yönetici, iki sakin, demo deprem, canlı harita

Bu sayfa jüri demosunu adım adım anlatır. Demo depremi **simülasyondur**; gerçek deprem
algılama sağlayıcısı (AFAD, Kandilli) bağlı değildir ve uygulama bunu açıkça yazar.

## Hazırlık (bir kez)

1. Bilgisayar sunucu olur. `.env` içinde geliştirme ayarları açık olmalı:
   `BK_ENV=development`, `BK_DEMO=1`, `BK_MANAGER_SIGNUP=1`.
2. Sunucuyu ağa açık başlat (proje kökünden):
   ```powershell
   .venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
   ```
3. Windows güvenlik duvarında 8000 portuna izin ver (yönetici PowerShell, bir kez):
   ```powershell
   New-NetFirewallRule -DisplayName "Bina Karti demo 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
   ```
4. Telefonlar bilgisayarla aynı Wi-Fi'da olmalı. APK'yı bilgisayarın ağ adresiyle derle
   (`ipconfig` → IPv4 adresi):
   ```powershell
   C:\dev\flutter\bin\flutter build apk --debug --dart-define=API_URL=http://192.168.1.246:8000
   ```
   Debug derleme gerekir: sunucu `http` (şifresiz) çalışır, yayın derlemesi buna izin vermez.
5. Üç telefona `mobile\build\app\outputs\flutter-apk\app-debug.apk` kurulur.
   Bildirim ve konum izinlerine "izin ver" denir.

## Sahnede

| Adım | Kim | Ne yapılır | Ne görülür |
| --- | --- | --- | --- |
| 1 | Yönetici | "Bina yöneticisiyim" → kayıt / giriş | Hesap sunucuda oluşur, parola düz metin saklanmaz |
| 2 | Yönetici | "Bina nerede?" ekranı GPS ile konumu alır; adres alanları; kroki | Gerçek harita (OpenStreetMap) |
| 3 | Yönetici | "Kaydet ve N daire kodu üret" | Kodlar sunucuda üretilir, "Sunucuda · canlı" |
| 4 | Sakin 1, Sakin 2 | Kendi telefonunda daire kodunu yazar, adını girer | Yöneticinin ekranında "katıldı" sayısı birkaç saniyede artar |
| 5 | Yönetici | "Demo deprem başlat" → onay | Olay `simulated_official`, "DEMO DEPREM (simülasyon)" |
| 6 | Sakinler | — | Telefon alarm sesiyle çalar, uygulama "Afet modu"na geçer |
| 7 | Sakin 1 | "Konumumla gönder" açık → "Güvendeyim" | "Sunucuya iletildi · saat · konumla" |
| 8 | Sakin 2 | "Tehlikedeyim · yardım lazım" (isteğe bağlı not) | Aynı onay |
| 9 | Yönetici | Canlı yoklama haritası | Isı haritası: kırmızı yardım, yeşil güvende; isimsiz liste |
| 10 | Yönetici | "Olayı kapat" | Yoklama biter |

Yönetici uygulamayı kapatıp açarsa: giriş yapınca "Bu binayı zaten yönetiyorsun" sorusu çıkar,
"Haritayı aç" doğrudan canlı haritaya götürür.

## Dürüst sınırlar

- **Alarm nasıl geliyor:** Firebase (FCM) yapılandırılmadıysa telefon sunucuyu 3 saniyede bir
  yoklar ve yerel alarm bildirimi çalar. Bu yalnızca uygulama açıkken ya da kısa süre arka
  plandayken çalışır. Uygulama tamamen kapalıyken çalması için FCM gerekir (`docs/push.md`).
- **Konum:** Yalnızca kişi "Konumumla gönder" açıkken paylaşılır. Kapalıysa harita binanın
  kayıtlı konumunu kullanır. Konum yalnızca yönetici ve olay sırasında yetkili ekip görür;
  sakinler başkalarının konumunu göremez.
- **Isı haritası:** Yönetici ve ekip haritasında isim, not, telefon ya da sağlık bilgisi yoktur.
- **"Tehlikede (sistem)":** Hiç yanıt gelmeyen kişi belirli bir süre sonra sistem tarafından
  doğrulanmamış uyarı olarak gösterilir. "Enkazda" ya da "mahsur" anlamına gelmez.
- **Harita karoları:** `tile.openstreetmap.org` kullanım politikası demo / düşük trafik için
  uygundur. Gerçek kullanımda kendi karo sunucusu ya da ücretli bir sağlayıcı gerekir.
