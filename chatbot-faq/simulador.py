"""
Simulador por consola: probar el bot sin WhatsApp ni servidor.

    python simulador.py
Escribí como un cliente. Comandos: /salir, /pendientes, /reactivar
"""

import os
import tempfile
from pathlib import Path

from bot import Bot
from conversaciones import Conversaciones
from motor_faq import MotorFAQ

motor = MotorFAQ.desde_archivo(Path(__file__).with_name("faq.yaml"))
bot = Bot(motor, Conversaciones(os.path.join(tempfile.gettempdir(), "chatbot_simulador.db")))
CLIENTE = "cliente-prueba"

faltan = motor.datos_pendientes()
print("SuperMayorista · simulador del chatbot")
if faltan:
    print("Datos a confirmar en faq.yaml:", ", ".join(faltan))
print("Comandos: /salir /pendientes /reactivar\n")

while True:
    try:
        texto = input("Cliente > ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if not texto:
        continue
    if texto == "/salir":
        break
    if texto == "/pendientes":
        print(bot.conv.pendientes() or "Sin pendientes")
        continue
    if texto == "/reactivar":
        bot.conv.reactivar("simulador", CLIENTE)
        print("(bot reactivado)")
        continue
    respuestas = bot.procesar("simulador", CLIENTE, texto)
    if not respuestas:
        print("Bot    > (en pausa: atiende una persona)\n")
    for r in respuestas:
        print("Bot    > " + r.replace("\n", "\n         ") + "\n")
