"""
Orquestador del chatbot · SuperMayorista FAQ
=======================================

Une el motor (qué responder) con el registro (qué pasó antes). Es el mismo
para todos los canales: WhatsApp, Telegram o la API para el portal B2B.

    bot = Bot(MotorFAQ.desde_archivo("faq.yaml"), Conversaciones("conversaciones.db"))
    mensajes = bot.procesar("whatsapp", "5491122334455", "a qué hora abren?")
"""

from __future__ import annotations

import logging
import time
from typing import List, Optional

from conversaciones import Conversaciones
from motor_faq import MotorFAQ

log = logging.getLogger("retail.bot")


class Bot:
    def __init__(self, motor: MotorFAQ, conv: Conversaciones):
        self.motor = motor
        self.conv = conv

    def recargar(self, motor: MotorFAQ) -> None:
        self.motor = motor

    def procesar(self, canal: str, cliente: str, texto: str,
                 nombre: Optional[str] = None, msg_id: Optional[str] = None) -> List[str]:
        """Devuelve la lista de mensajes a enviar (puede ser vacía)."""
        if self.conv.ya_procesado(msg_id):
            log.info("duplicado ignorado %s", msg_id)
            return []

        self.conv.registrar(canal, cliente, "entrante", texto, nombre=nombre)

        if self.conv.esta_pausado(canal, cliente):
            # Una persona está atendiendo: el bot no interviene.
            self.conv.marcar_pendiente(canal, cliente)
            log.info("%s:%s en pausa, sin respuesta automática", canal, cliente)
            return []

        r = self.motor.responder(texto)
        mensajes = r.mensajes

        # No repetir el mensaje automático largo en la misma sesión.
        if r.tipo == "automatica" and self._automatica_reciente(canal, cliente):
            mensajes = [self.motor.r["recibido"]]

        if r.pendiente:
            self.conv.marcar_pendiente(canal, cliente)
        if r.pedir_humano:
            self.conv.pausar(canal, cliente, float(self.motor.config.get("pausa_humano_horas", 4)))

        for m in mensajes:
            self.conv.registrar(canal, cliente, "saliente", m, tipo=r.tipo, temas=r.temas)
        return mensajes

    def respuesta_del_equipo(self, canal: str, cliente: str, texto: str) -> None:
        """Alguien del equipo contestó a mano (eco de la app WhatsApp Business)."""
        self.conv.registrar(canal, cliente, "equipo", texto, tipo="equipo")
        self.conv.pausar(canal, cliente, float(self.motor.config.get("pausa_humano_horas", 4)))
        self.conv.marcar_pendiente(canal, cliente, False)

    def _automatica_reciente(self, canal: str, cliente: str) -> bool:
        horas = float(self.motor.config.get("nueva_sesion_horas", 12))
        limite = time.time() - horas * 3600
        for m in reversed(self.conv.historial(canal, cliente, limite=20)):
            if m["ts"] < limite:
                return False
            if m["direccion"] == "saliente" and m["tipo"] == "automatica":
                return True
        return False
