"""Algoritmanın tüm eşikleri ve ağırlıkları.

Buradaki her değer VARSAYIMDIR; raporda böyle beyan edilir ve pilotta itfaiye ve AFAD
uzmanlarıyla ayarlanır. Kodun başka hiçbir yerinde sabit eşik yazılmaz.
"""

# --- B. Yoklama birleştirme (Bölüm 1.4) -------------------------------------------
# Kaynak seviyesi: ekip > kendisi > aynı bina / hane / komşu > dışarıdan
SOURCE_LEVEL = {
    "team": 4,
    "self": 3,
    "household": 2,
    "neighbor": 2,
    "outside": 1,
}

# Kötüden iyiye: yardım lazım > haber yok > muhtemelen güvende > dışarıda > güvende
# Büyük sayı = daha kötü. Aynı seviyede çelişkide kötü olan kazanır.
STATUS_SEVERITY = {
    "needs_help": 4,
    "no_news": 3,
    "probably_safe": 2,
    "outside": 1,
    "safe": 0,
}

# "Muhtemelen güvende" kişinin telefonu kaç dakikada bir tekrar sorar
PROBABLY_SAFE_REASK_MIN = 3

# --- A. Tetikleme ------------------------------------------------------------------
# (en küçük büyüklük, en büyük büyüklük dahil değil, binaya en fazla uzaklık km)
QUAKE_DISTANCE_RULES = [
    (4.5, 5.5, 30.0),
    (5.5, 6.5, 80.0),
    (6.5, 99.0, 200.0),
]
SHAKE_MIN_DEVICES = 2
SHAKE_WINDOW_SEC = 10
DAMAGE_MIN_DEVICES = 2
ROLLCALL_COOLDOWN_MIN = 30

# --- C. Binada olma olasılığı ------------------------------------------------------
# (başlangıç saati dahil, bitiş saati hariç, p0)
BASELINE_BY_HOUR = [
    (0, 7, 0.90),
    (7, 18, 0.50),
    (18, 24, 0.80),
]
OTHER_BUILDING_BASELINE = 0.03       # kişinin seçili olmayan diğer kayıtlı binaları
SELECTION_FRESH_DAYS = 7             # seçim bundan eskiyse takvimle çelişince takvim esas
SIGNAL_WEIGHTS = {
    "far_300m_60min": -4.4,          # son 60 dk binadan 300 m'den uzakta görüldü
    "wifi_10min": +2.2,              # son 10 dk binanın Wi-Fi ağına bağlıydı
    "near_50m_30min": +5.0,          # son 30 dk binanın 50 m yakınındaydı
    "away_mode": -5.0,               # "Uzaktayım" modu açık
}
# Sinyalin geçerli sayıldığı süre (dakika); adı da bu süreyi söyler
SIGNAL_WINDOW_MIN = {
    "far_300m_60min": 60,
    "wifi_10min": 10,
    "near_50m_30min": 30,
}
GUEST_DEFAULT_HOURS = 24

# --- D. Öncelik puanı --------------------------------------------------------------
V_CHILD = 0.5          # bebek ya da küçük çocuk
V_DISABLED = 0.5       # yatalak ya da engelli
V_ELDERLY = 0.3        # 65 yaş üstü
V_MAX = 2.0
Y_NEEDS_HELP = 2.0
Y_SOUND_VERIFIED = 1.5      # doğrulanmış ya da sakin/ekip kaynaklı "ses duyuldu"
Y_SOUND_UNVERIFIED = 1.25   # doğrulanmamış tek dış bildirim
NIGHT_HOURS = (0, 7)

# --- E. Kaynak eşleştirme ----------------------------------------------------------
DISPATCH_RADIUS_M = 200
ALERT_TIMEOUT_SEC = 60
HEAVY_RESOURCES = ("jack", "crowbar")   # yalnızca ağır hasar / çöktü ise gerekir
ALWAYS_RESOURCES = ("first_aid",)

# --- F. Şehir haritası -------------------------------------------------------------
CITY_DAMAGE_MULTIPLIER = 1.5

# --- G. Bina dışından bildirim -----------------------------------------------------
EXTERNAL_MAX_DISTANCE_M = 150
EXTERNAL_WINDOW_AFTER_QUAKE_H = 72
EXTERNAL_VERIFY_WINDOW_MIN = 10
EXTERNAL_VERIFY_MIN_DEVICES = 2
EXTERNAL_RATE_LIMIT = 5              # 10 dakikada en fazla 5 dış bildirim
EXTERNAL_RATE_WINDOW_MIN = 10
UNREGISTERED_CLUSTER_M = 30          # kayıtsız bina olaylarını aynı bina saymak için
DAMAGE_LEVEL_SCORE = {
    "heavy_damage": 1.0,
    "partial_collapse": 2.0,
    "total_collapse": 3.0,
}
VERIFIED_MULTIPLIER = 1.5
SOUND_MULTIPLIER = 1.5
