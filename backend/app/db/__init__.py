"""Yeni veritabanı katmanı (Alembic ile yönetilir).

- base.py: Declarative taban, kısıt adlandırma kuralı, zaman damgası ve UUID yardımcıları.
- session.py: DATABASE_URL'den motor ve oturum.
- join_codes.py: daire kodunun güvenli özeti (kodun kendisi saklanmaz).

Modeller app/models/ altındadır. Eski prototip tabloları (app/models/tables.py, "proto_" önekli)
bu katmana dahil değildir; uç noktalar yeni modellere taşınınca kaldırılacaktır.
"""
