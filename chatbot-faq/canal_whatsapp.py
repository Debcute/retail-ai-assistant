"""
Canal WhatsApp (WhatsApp Business Platform · Cloud API de Meta)
================================================================

- verificar_firma(): valida que el webhook venga de Meta (X-Hub-Signature-256).
- extraer_eventos(): convierte el JSON de Meta en eventos simples.
- enviar_texto(): manda una respuesta de texto.
- enviar_lista(): manda un mensaje de lista (menú de bienvenida, hasta 10 opciones).

Funciona con el número en "coexistencia": la app WhatsApp Business sigue
activa en el celular de Atención al Cliente y el bot responde por la API.
Cuando alguien del equipo contesta a mano desde la app, Meta envía un "eco"
(campo smb_message_echoes) y el bot se pone en pausa con ese cliente.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Dict, List, Optional

import httpx

log = logging.getLogger("retail.whatsapp")


def verificar_firma(cuerpo: bytes, firma_header: Optional[str], app_secret: str) -> bool:
    if not app_secret:
        return True  # sin secreto configurado (solo pruebas locales)
    if not firma_header or not firma_header.startswith("sha256="):
        return False
    esperado = hmac.new(app_secret.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, firma_header.split("=", 1)[1])


def _texto_de(msg: Dict) -> str:
    tipo = msg.get("type")
    if tipo == "text":
        return msg.get("text", {}).get("body", "")
    if tipo == "button":
        return msg.get("button", {}).get("text", "")
    if tipo == "interactive":
        it = msg.get("interactive", {})
        return (it.get("button_reply") or it.get("list_reply") or {}).get("title", "")
    # audio, imagen, ubicación, sticker, etc.: el bot no los interpreta;
    # entran como consulta no reconocida y quedan para una persona.
    return f"[{tipo or 'mensaje'}]"


def extraer_eventos(payload: Dict) -> List[Dict]:
    """
    Devuelve una lista de eventos:
      {"tipo": "entrante", "cliente", "nombre", "texto", "msg_id"}
      {"tipo": "eco",      "cliente", "texto", "msg_id"}   (respuesta manual del equipo)
    Los avisos de estado (enviado / entregado / leído) se ignoran.
    """
    eventos: List[Dict] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            campo = change.get("field")
            v = change.get("value", {}) or {}

            if campo == "messages":
                nombres = {c.get("wa_id"): c.get("profile", {}).get("name") for c in v.get("contacts", [])}
                for msg in v.get("messages", []):
                    eventos.append({
                        "tipo": "entrante",
                        "cliente": msg.get("from"),
                        "nombre": nombres.get(msg.get("from")),
                        "texto": _texto_de(msg),
                        "msg_id": msg.get("id"),
                    })

            elif campo == "smb_message_echoes":
                for eco in v.get("message_echoes", []):
                    eventos.append({
                        "tipo": "eco",
                        "cliente": eco.get("to"),
                        "texto": _texto_de(eco),
                        "msg_id": eco.get("id"),
                    })
    return eventos


def numero_para_envio(wa_id: str, quitar_9_argentina: bool) -> str:
    """
    Argentina: WhatsApp informa los celulares como 549 + área + número, pero en
    algunos entornos de prueba la API solo acepta enviar a 54 + área + número.
    Si los envíos fallan con "número no permitido", activar WA_AR_QUITAR_9=1.
    """
    if quitar_9_argentina and wa_id.startswith("549") and len(wa_id) == 13:
        return "54" + wa_id[3:]
    return wa_id


class ClienteWhatsApp:
    def __init__(self, token: str, phone_number_id: str, version: str = "v25.0", quitar_9_ar: bool = False):
        self.token = token
        self.url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        self.quitar_9_ar = quitar_9_ar

    async def enviar_texto(self, para: str, texto: str) -> bool:
        return await self._enviar(para, {
            "type": "text",
            "text": {"preview_url": False, "body": texto[:4096]},
        })

    async def enviar_lista(self, para: str, texto: str, boton: str, opciones: List[Dict],
                           seccion: str = "") -> bool:
        """
        Mensaje de lista: el cliente toca el botón y elige una opción.
        opciones: [{"tema": "horarios", "titulo": "⏰ Horarios", "descripcion": "..."}]
        Cuando el cliente elige una llega interactive.list_reply y
        _texto_de() lo convierte en el título de la opción.
        """
        filas = []
        for o in opciones[:10]:
            fila = {"id": o["tema"], "title": o["titulo"][:24]}
            if o.get("descripcion"):
                fila["description"] = o["descripcion"][:72]
            filas.append(fila)
        seccion_wa: Dict = {"rows": filas}
        if seccion:
            seccion_wa["title"] = seccion[:24]
        return await self._enviar(para, {
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": texto[:1024]},
                "action": {"button": boton[:20], "sections": [seccion_wa]},
            },
        })

    async def _enviar(self, para: str, contenido: Dict) -> bool:
        cuerpo = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": numero_para_envio(para, self.quitar_9_ar),
            **contenido,
        }
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                r = await http.post(self.url, json=cuerpo, headers={"Authorization": f"Bearer {self.token}"})
            if r.status_code >= 300:
                log.error("WhatsApp rechazó el envío a %s: %s %s", para, r.status_code, r.text[:300])
                return False
            return True
        except httpx.HTTPError as e:
            log.error("Error de red enviando a WhatsApp: %s", e)
            return False
