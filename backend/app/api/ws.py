"""WS /ws/buildings/{id}: durum değişikliklerini iter; veri /state ile aynı rol kurallarına uyar.

Tarayıcı WebSocket'i başlık gönderemediği için belirteçler sorgu parametresiyle gelir:
  ?device_token=...&account_token=...&lat=..&lng=..
"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.notify import Auth

router = APIRouter()


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


@router.websocket("/ws/buildings/{building_id}")
async def building_ws(ws: WebSocket, building_id: str):
    q = ws.query_params
    auth = Auth(q.get("device_token"), q.get("account_token"), _float(q.get("lat")), _float(q.get("lng")))
    hub = ws.app.state.hub
    if not await hub.connect(building_id, ws, auth):
        return
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        hub.disconnect(building_id, ws)
