"""WebSocket yayını: WS /ws/buildings/{id} durum değişikliklerini iter (değişiklik notu 2, 2.2).

Gönderilen veri /state ile aynı rol kurallarına uyar: her bağlantı açılırken kimliği
doğrulanır (cihaz ve/veya hesap belirteci), değişiklikte durum her bağlantı için o bağlantının
rolüyle ayrı hesaplanır. Rolü düşen bağlantı (ör. olay kapanınca ekip, yakındaki yardımcı)
kapatılır. Bağlantı koparsa istemci 5 saniyede bir GET /buildings/{id}/state?since= sorar.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool


@dataclass(frozen=True)
class Auth:
    device_token: str | None = None
    account_token: str | None = None
    lat: float | None = None
    lng: float | None = None


class Forbidden(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


# builder(building_id, auth) -> durum sözlüğü; yetki yoksa Forbidden fırlatır. Senkrondur
# (veritabanı oturumu açar), iş parçacığı havuzunda çalıştırılır.
Builder = Callable[[str, Auth], dict]


class Hub:
    def __init__(self, builder: Builder | None = None) -> None:
        self.builder = builder
        self._rooms: dict[str, dict[WebSocket, Auth]] = defaultdict(dict)
        self._version: dict[str, int] = defaultdict(int)

    async def connect(self, building_id: str, ws: WebSocket, auth: Auth) -> bool:
        """Bağlantıyı kabul eder ve ilk durumu gönderir. Yetki yoksa 4403 ile kapatır."""
        await ws.accept()
        try:
            state = await self._build(building_id, auth)
        except Forbidden as e:
            await ws.send_json({"type": "forbidden", "detail": e.detail})
            await ws.close(code=4403)
            return False
        self._rooms[building_id][ws] = auth
        await ws.send_json({"type": "state", "building_id": building_id,
                            "version": self._version[building_id], "state": state})
        return True

    def disconnect(self, building_id: str, ws: WebSocket) -> None:
        self._rooms[building_id].pop(ws, None)

    def listeners(self, building_id: str) -> int:
        return len(self._rooms[building_id])

    async def _build(self, building_id: str, auth: Auth) -> dict:
        if self.builder is None:
            return {}
        return jsonable_encoder(await run_in_threadpool(self.builder, building_id, auth))

    async def broadcast(self, building_id: str, payload: dict | None = None) -> None:
        self._version[building_id] += 1
        version = self._version[building_id]
        reason = (payload or {}).get("reason")
        for ws, auth in list(self._rooms[building_id].items()):
            try:
                state = await self._build(building_id, auth)
                await ws.send_json({"type": "state", "building_id": building_id, "version": version,
                                    "reason": reason, "state": state})
            except Forbidden as e:
                self.disconnect(building_id, ws)
                try:
                    await ws.send_json({"type": "forbidden", "detail": e.detail})
                    await ws.close(code=4403)
                except Exception:
                    pass
            except Exception:
                self.disconnect(building_id, ws)

    async def broadcast_many(self, building_ids, payload: dict | None = None) -> None:
        await asyncio.gather(*(self.broadcast(b, payload) for b in set(building_ids)))
