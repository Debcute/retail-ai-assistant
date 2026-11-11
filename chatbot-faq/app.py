"""
Servicio web del chatbot · SuperMayorista FAQ
========================================

    uvicorn app:app --host 0.0.0.0 --port 8090

Rutas:
  GET  /webhook/whatsapp   verificación del webhook (Meta la llama una vez)
  POST /webhook/whatsapp   mensajes de clientes y ecos del equipo
  POST /webhook/telegram   mensajes de Telegram (opcional)
  POST /v1/faq             para el portal B2B u otro sistema: {cliente, texto} -> {mensajes}
  GET  /v1/pendientes      clientes que esperan respuesta de una persona
  POST /v1/reactivar       {canal, cliente}: el bot vuelve a responder a ese cliente
  GET  /v1/resumen         contadores
  POST /v1/recargar        vuelve a leer faq.yaml sin reiniciar
  GET  /v1/salud           estado y datos que faltan confirmar
Las rutas /v1/* (salvo salud) piden el encabezado  Authorization: Bearer <API_TOKEN>.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from bot import Bot
from canal_telegram import ClienteTelegram, extraer_mensaje
from canal_whatsapp import ClienteWhatsApp, extraer_eventos, verificar_firma
from conversaciones import Conversaciones
from motor_faq import MotorFAQ

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("retail.app")

BASE = Path(__file__).parent
FAQ_PATH = os.getenv("FAQ_PATH", str(BASE / "faq.yaml"))
DB_PATH = os.getenv("DB_PATH", str(BASE / "conversaciones.db"))
API_TOKEN = os.getenv("API_TOKEN", "")

WA_VERIFY_TOKEN = os.getenv("WA_VERIFY_TOKEN", "")
WA_APP_SECRET = os.getenv("WA_APP_SECRET", "")
WA_TOKEN = os.getenv("WA_TOKEN", "")
WA_PHONE_NUMBER_ID = os.getenv("WA_PHONE_NUMBER_ID", "")
WA_GRAPH_VERSION = os.getenv("WA_GRAPH_VERSION", "v25.0")
WA_AR_QUITAR_9 = os.getenv("WA_AR_QUITAR_9", "0") == "1"

TG_TOKEN = os.getenv("TG_TOKEN", "")
TG_SECRET = os.getenv("TG_SECRET", "")

bot = Bot(MotorFAQ.desde_archivo(FAQ_PATH), Conversaciones(DB_PATH))
whatsapp = ClienteWhatsApp(WA_TOKEN, WA_PHONE_NUMBER_ID, WA_GRAPH_VERSION, WA_AR_QUITAR_9) if WA_TOKEN else None
telegram = ClienteTelegram(TG_TOKEN) if TG_TOKEN else None

@asynccontextmanager
async def inicio(_app):
    faltan = bot.motor.datos_pendientes()
    if faltan:
        log.warning("Datos sin confirmar en faq.yaml (el bot no los envía y deriva a una persona): %s",
                    ", ".join(faltan))
    log.info("Canales activos: WhatsApp=%s Telegram=%s", bool(whatsapp), bool(telegram))
    yield


app = FastAPI(title="SuperMayorista · Chatbot de preguntas frecuentes", version="1.0", lifespan=inicio)


def requiere_token(authorization: Optional[str] = Header(None)) -> None:
    if not API_TOKEN:
        raise HTTPException(503, "API_TOKEN no configurado")
    if authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(401, "Token inválido")


# ------------------------------------------------------------------ WhatsApp
@app.get("/webhook/whatsapp", response_class=PlainTextResponse)
def wa_verificar(mode: str = Query(None, alias="hub.mode"),
                 token: str = Query(None, alias="hub.verify_token"),
                 challenge: str = Query(None, alias="hub.challenge")):
    if mode == "subscribe" and WA_VERIFY_TOKEN and token == WA_VERIFY_TOKEN:
        return challenge or ""
    raise HTTPException(403, "Verificación rechazada")


async def _atender_whatsapp(eventos) -> None:
    for ev in eventos:
        if ev["tipo"] == "eco":
            bot.respuesta_del_equipo("whatsapp", ev["cliente"], ev["texto"])
            continue
        respuestas = bot.procesar("whatsapp", ev["cliente"], ev["texto"], ev.get("nombre"), ev.get("msg_id"))
        for texto in respuestas:
            if not whatsapp:
                log.info("[sin WA_TOKEN] respuesta a %s: %s", ev["cliente"], texto[:80])
                continue
            await _enviar_whatsapp(ev["cliente"], texto)


async def _enviar_whatsapp(cliente: str, texto: str) -> None:
    """La bienvenida sale como mensaje de lista; si Meta la rechaza, como texto numerado."""
    lista = bot.motor.menu_lista
    if lista and texto == bot.motor.r["bienvenida"]:
        if await whatsapp.enviar_lista(cliente, str(lista["texto"]).strip(), lista["boton"],
                                       lista["opciones"], lista.get("seccion", "")):
            return
        log.warning("No se pudo enviar la lista a %s; se envía el menú en texto", cliente)
    await whatsapp.enviar_texto(cliente, texto)


@app.post("/webhook/whatsapp")
async def wa_recibir(request: Request, tareas: BackgroundTasks):
    cuerpo = await request.body()
    if not verificar_firma(cuerpo, request.headers.get("X-Hub-Signature-256"), WA_APP_SECRET):
        raise HTTPException(401, "Firma inválida")
    try:
        payload = json.loads(cuerpo or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "JSON inválido")
    eventos = extraer_eventos(payload)
    if eventos:
        tareas.add_task(_atender_whatsapp, eventos)
    return {"ok": True}  # Meta necesita un 200 rápido


# ------------------------------------------------------------------ Telegram
@app.post("/webhook/telegram")
async def tg_recibir(request: Request, tareas: BackgroundTasks,
                     secreto: Optional[str] = Header(None, alias="X-Telegram-Bot-Api-Secret-Token")):
    if TG_SECRET and secreto != TG_SECRET:
        raise HTTPException(401, "Secreto inválido")
    m = extraer_mensaje(await request.json())
    if m:
        async def atender():
            for texto in bot.procesar("telegram", m["cliente"], m["texto"], m["nombre"], m["msg_id"]):
                if telegram:
                    await telegram.enviar_texto(m["cliente"], texto)
        tareas.add_task(atender)
    return {"ok": True}


# ----------------------------------------------------------- API (portal B2B)
class Consulta(BaseModel):
    cliente: str
    texto: str
    canal: str = "api"
    nombre: Optional[str] = None
    msg_id: Optional[str] = None


class Reactivar(BaseModel):
    canal: str
    cliente: str


@app.post("/v1/faq", dependencies=[Depends(requiere_token)])
def api_faq(c: Consulta):
    mensajes = bot.procesar(c.canal, c.cliente, c.texto, c.nombre, c.msg_id)
    return {"mensajes": mensajes, "en_pausa": bot.conv.esta_pausado(c.canal, c.cliente)}


@app.get("/v1/pendientes", dependencies=[Depends(requiere_token)])
def api_pendientes():
    return {"pendientes": bot.conv.pendientes()}


@app.post("/v1/reactivar", dependencies=[Depends(requiere_token)])
def api_reactivar(r: Reactivar):
    bot.conv.reactivar(r.canal, r.cliente)
    return {"ok": True}


@app.get("/v1/resumen", dependencies=[Depends(requiere_token)])
def api_resumen():
    return bot.conv.resumen()


@app.post("/v1/recargar", dependencies=[Depends(requiere_token)])
def api_recargar():
    try:
        bot.recargar(MotorFAQ.desde_archivo(FAQ_PATH))
    except Exception as e:  # YAML mal escrito: se mantiene la versión anterior
        raise HTTPException(400, f"faq.yaml tiene un error, se mantiene la versión anterior: {e}")
    return {"ok": True, "datos_a_confirmar": bot.motor.datos_pendientes()}


@app.get("/v1/salud")
def salud():
    return {"ok": True, "whatsapp": bool(whatsapp), "telegram": bool(telegram),
            "datos_a_confirmar": bot.motor.datos_pendientes()}
