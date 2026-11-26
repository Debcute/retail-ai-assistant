"""
API del Módulo IA para el portal B2B (y luego para el canal 2).

  POST /v1/mensaje    {"comprador_id": "C-1024", "texto": "...", "canal": "portal"}
  POST /v1/confirmar  {"comprador_id": "C-1024", "eleccion": "1A, 2B"}
  GET  /v1/salud

Correr:  uvicorn api:app --host 127.0.0.1 --port 8080
(En el servidor queda detrás de Nginx/Caddy con HTTPS y token, según el documento de integración.)
"""
import os
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from harness import crear_harness

app = FastAPI(title="Módulo IA · SuperMayorista")
harness = crear_harness()
TOKEN = os.getenv("MODULO_IA_TOKEN", "cambiar-este-token")


class Mensaje(BaseModel):
    comprador_id: str
    texto: str
    canal: str = "portal"


class Confirmacion(BaseModel):
    comprador_id: str
    eleccion: str


def _auth(authorization: str | None):
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "Token inválido")


@app.get("/v1/salud")
def salud():
    return {"ok": True}


@app.post("/v1/mensaje")
def mensaje(m: Mensaje, authorization: str | None = Header(None)):
    _auth(authorization)
    r = harness.procesar(m.comprador_id, m.texto, m.canal)
    return {"respuesta": r.texto, "pedido": r.pedido, "opciones": r.opciones, "tiempos_ms": r.tiempos_ms}


@app.post("/v1/confirmar")
def confirmar(c: Confirmacion, authorization: str | None = Header(None)):
    _auth(authorization)
    r = harness.confirmar(c.comprador_id, c.eleccion)
    return {"respuesta": r.texto, "pedido_erp": r.pedido_erp}
