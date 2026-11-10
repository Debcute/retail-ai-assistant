"""
Canal Telegram (opcional)
=========================

Sirve para probar el bot con clientes o con el equipo sin esperar la
aprobación de Meta. Mismo motor y mismas respuestas que WhatsApp.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional

import httpx

log = logging.getLogger("retail.telegram")


def extraer_mensaje(update: Dict) -> Optional[Dict]:
    msg = update.get("message") or update.get("edited_message")
    if not msg or "chat" not in msg:
        return None
    texto = msg.get("text") or ("[audio]" if "voice" in msg else "[mensaje]")
    if texto.startswith("/start"):
        texto = "hola"
    return {
        "cliente": str(msg["chat"]["id"]),
        "nombre": (msg.get("from") or {}).get("first_name"),
        "texto": texto,
        "msg_id": f"tg-{update.get('update_id')}",
    }


class ClienteTelegram:
    def __init__(self, token: str):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"

    async def enviar_texto(self, chat_id: str, texto: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                r = await http.post(self.url, json={"chat_id": chat_id, "text": texto[:4096]})
            if r.status_code >= 300:
                log.error("Telegram rechazó el envío: %s %s", r.status_code, r.text[:300])
                return False
            return True
        except httpx.HTTPError as e:
            log.error("Error de red con Telegram: %s", e)
            return False
