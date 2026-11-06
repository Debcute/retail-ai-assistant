import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from bot import Bot  # noqa: E402
from canal_whatsapp import extraer_eventos, numero_para_envio, verificar_firma  # noqa: E402
from conversaciones import Conversaciones  # noqa: E402
from motor_faq import TEMAS_FAQ, MotorFAQ  # noqa: E402


@pytest.fixture
def datos():
    with open(RAIZ / "faq.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@pytest.fixture
def motor(datos):
    """faq.yaml tal como está (es lo que se instala en el servidor)."""
    return MotorFAQ(datos)


@pytest.fixture
def motor_con_pendientes(datos):
    """faq.yaml con datos sin confirmar, para probar la regla de seguridad."""
    r = datos["respuestas"]
    r["pagos"] = "💳 Medios de cobro:\n[a confirmar]\n"
    r["sucursales"] = r["sucursales"].rstrip("\n") + "\n* [a confirmar]: otra sucursal\n"
    return MotorFAQ(datos)


# ------------------------------------------------------------- faq.yaml
def test_faq_sin_datos_pendientes(motor):
    """Lo que se instala en el servidor no puede tener datos [a confirmar]."""
    assert motor.datos_pendientes() == []


def test_cada_tema_tiene_respuesta_y_palabras(datos):
    for tema in TEMAS_FAQ:
        assert tema in datos["respuestas"], tema
        assert datos["palabras_clave"].get(tema), tema


def test_menu_coincide_con_bienvenida(datos):
    """Cada número del menú aparece en la bienvenida y apunta a un tema existente."""
    bienvenida = datos["respuestas"]["bienvenida"]
    for numero, tema in datos["menu"].items():
        assert f"{numero}. " in bienvenida, numero
        assert tema in TEMAS_FAQ, tema


# ------------------------------------------ menú de lista (WhatsApp)
def _largo_whatsapp(texto):
    """WhatsApp cuenta en UTF-16: un emoji suele contar como 2."""
    return len(texto.encode("utf-16-le")) // 2


def test_lista_respeta_limites_de_whatsapp(datos):
    lista = datos["menu_lista"]
    assert 0 < len(str(lista["texto"]).strip()) <= 1024
    assert 0 < _largo_whatsapp(lista["boton"]) <= 20
    assert _largo_whatsapp(lista.get("seccion", "")) <= 24
    assert 1 <= len(lista["opciones"]) <= 10
    for o in lista["opciones"]:
        assert _largo_whatsapp(o["titulo"]) <= 24, o
        assert _largo_whatsapp(o.get("descripcion", "")) <= 72, o


def test_lista_tiene_las_mismas_opciones_que_el_menu(datos):
    temas = [o["tema"] for o in datos["menu_lista"]["opciones"]]
    assert temas == list(datos["menu"].values())
    assert len(set(o["titulo"] for o in datos["menu_lista"]["opciones"])) == len(temas)


def test_elegir_cada_opcion_responde_su_tema(motor, datos):
    """Al elegir una opción de la lista llega su título: tiene que reconocerse como ese tema."""
    for o in datos["menu_lista"]["opciones"]:
        assert motor.detectar_temas(o["titulo"]) == [o["tema"]], o


def test_respuesta_de_lista_se_lee_como_titulo():
    p = {"entry": [{"changes": [{"field": "messages", "value": {"messages": [
        {"from": "549111", "id": "w2", "type": "interactive",
         "interactive": {"type": "list_reply",
                         "list_reply": {"id": "pagos", "title": "💳 Medios de cobro",
                                        "description": "Tarjetas, transferencia, QR y cuotas"}}}]}}]}]}
    assert extraer_eventos(p)[0]["texto"] == "💳 Medios de cobro"


def test_enviar_lista_arma_el_mensaje_interactivo(datos):
    import asyncio
    from canal_whatsapp import ClienteWhatsApp
    enviado = {}

    class Falso(ClienteWhatsApp):
        async def _enviar(self, para, contenido):
            enviado.update(contenido)
            return True

    lista = datos["menu_lista"]
    asyncio.run(Falso("t", "1").enviar_lista("549111", lista["texto"], lista["boton"],
                                             lista["opciones"], lista["seccion"]))
    it = enviado["interactive"]
    assert enviado["type"] == "interactive" and it["type"] == "list"
    assert "SuperMayorista" in it["body"]["text"]
    assert it["action"]["button"] == "Ver opciones"
    seccion = it["action"]["sections"][0]
    assert seccion["title"] == "Consultas frecuentes" and len(seccion["rows"]) == 6
    assert seccion["rows"][0] == {"id": "sucursales", "title": "📍 Sucursales",
                                  "description": "Dirección y cómo llegar"}


def test_marca_con_m_minuscula():
    texto = (RAIZ / "faq.yaml").read_text(encoding="utf-8")
    assert "Supermayorista" not in texto


# ------------------------------------------------------------------ motor
@pytest.mark.parametrize("texto,temas", [
    ("¿Dónde quedan?", ["sucursales"]),
    ("Dónde quedan y a qué hora abren?", ["sucursales", "horarios"]),
    ("ACEPTAN TARJETA DE CRÉDITO", ["pagos"]),
    ("se puede pagar con mercado pago?", ["pagos"]),
    ("tienen cuotas sin interés con Visa?", ["pagos"]),
    ("abren el domingo?", ["horarios"]),
    ("trabajan el feriado del 25 de mayo?", ["feriados"]),
    ("tienen ofertas?", ["ofertas"]),
    ("hay alguna promo esta semana?", ["ofertas"]),
    ("4", ["pagos"]),
    ("5", ["ofertas"]),
    ("6", ["humano"]),
])
def test_detecta_temas(motor, texto, temas):
    assert motor.detectar_temas(texto) == temas


def test_no_confunde_ahora_con_hora(motor):
    assert "horarios" not in motor.detectar_temas("ahora no puedo")


def test_no_confunde_interesa_con_pagos(motor):
    assert "pagos" not in motor.detectar_temas("me interesa el arroz")


def test_saludo_da_bienvenida(motor):
    r = motor.responder("Hola buenas tardes")
    assert r.tipo == "bienvenida" and not r.pendiente
    assert "1. Sucursales" in r.mensajes[0] and "5. Ofertas" in r.mensajes[0]
    assert "6. Hablar con una persona" in r.mensajes[0]
    assert "nimo" not in r.mensajes[0]


def test_no_entiende_manda_automatica(motor):
    r = motor.responder("tienen arroz largo fino?")
    assert r.tipo == "automatica" and r.pendiente
    assert "Gracias por comunicarte con SuperMayorista" in r.mensajes[0]


# ------------------------------------------------- respuestas confirmadas
def test_sucursal_solo_centro(motor):
    r = motor.responder("dónde quedan?")
    assert "Av. Ejemplo 1234" in r.mensajes[0] and "Norte" not in r.mensajes[0]
    assert not r.pendiente


def test_domingos_y_feriados(motor):
    assert "Domingos: 07:00 a 14:00" in motor.responder("abren los domingos?").mensajes[0]
    assert "07:00 a 14:00" in motor.responder("feriados").mensajes[0]


def test_medios_de_cobro(motor):
    r = motor.responder("aceptan tarjeta?")
    texto = r.mensajes[0]
    for medio in ["Efectivo", "débito", "crédito", "Transferencia", "QR", "Mercado Pago", "3 cuotas sin interés"]:
        assert medio in texto, medio
    assert not r.pendiente


def test_minimo_de_compra_ya_no_es_un_tema(motor):
    """Se sacó del bot: la consulta queda para una persona."""
    r = motor.responder("hay compra mínima?")
    assert r.tipo == "automatica" and r.pendiente
    assert "nimo" not in r.mensajes[0]


def test_ofertas_con_canal_de_whatsapp(motor):
    r = motor.responder("tienen ofertas?")
    assert "whatsapp.com/channel/" in r.mensajes[0] and "supermayorista.example.com" in r.mensajes[0]
    assert not r.pendiente


def test_automatica_incluye_toda_la_informacion(motor):
    auto = motor.respuesta_automatica()
    for dato in ["Av. Ejemplo 1234", "07:00 a 18:00", "Mercado Pago", "whatsapp.com/channel/"]:
        assert dato in auto, dato
    assert "[a confirmar]" not in auto and "nimo" not in auto


def test_pedir_persona(motor):
    r = motor.responder("quiero hablar con una persona")
    assert r.pedir_humano and r.tipo == "humano"


# ------------------------------------- regla de seguridad: [a confirmar]
def test_nunca_envia_dato_sin_confirmar(motor_con_pendientes):
    for texto in ["medios de pago", "mínimo de compra", "feriados", "horario", "direccion", "qwerty"]:
        for m in motor_con_pendientes.responder(texto).mensajes:
            assert "[a confirmar]" not in m, (texto, m)


def test_dato_pendiente_deriva_a_persona(motor_con_pendientes):
    r = motor_con_pendientes.responder("aceptan tarjeta?")
    assert r.pendiente and "persona" in r.mensajes[-1]
    assert motor_con_pendientes.datos_pendientes() == ["sucursales", "pagos"]


def test_envia_lo_confirmado_y_omite_lo_pendiente(motor_con_pendientes):
    r = motor_con_pendientes.responder("dónde quedan?")
    assert "Av. Ejemplo 1234" in r.mensajes[0] and "otra sucursal" not in r.mensajes[0]
    assert r.pendiente  # el equipo completa el dato que falta
    auto = motor_con_pendientes.respuesta_automatica()
    assert "Av. Ejemplo 1234" in auto and "Medios de cobro" not in auto and "[a confirmar]" not in auto


# -------------------------------------------------------------------- bot
@pytest.fixture
def bot(motor, tmp_path):
    return Bot(motor, Conversaciones(str(tmp_path / "t.db")))


def test_duplicado_no_responde_dos_veces(bot):
    assert bot.procesar("whatsapp", "549111", "horarios", msg_id="wamid.1")
    assert bot.procesar("whatsapp", "549111", "horarios", msg_id="wamid.1") == []


def test_pausa_tras_pedir_persona(bot):
    bot.procesar("whatsapp", "549111", "quiero hablar con un asesor")
    assert bot.procesar("whatsapp", "549111", "horarios?") == []
    assert bot.conv.pendientes()[0]["cliente"] == "549111"
    bot.conv.reactivar("whatsapp", "549111")
    assert bot.procesar("whatsapp", "549111", "horarios?")


def test_eco_del_equipo_pausa_al_bot(bot):
    bot.respuesta_del_equipo("whatsapp", "549222", "Hola, te atiendo yo")
    assert bot.procesar("whatsapp", "549222", "dónde quedan?") == []


def test_no_repite_automatica_larga(bot):
    primera = bot.procesar("whatsapp", "549333", "tienen arroz?")[0]
    segunda = bot.procesar("whatsapp", "549333", "y fideos?")[0]
    assert "Gracias por comunicarte" in primera
    assert segunda.startswith("Recibimos tu mensaje")


# --------------------------------------------------------------- whatsapp
PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "123"},
        "contacts": [{"wa_id": "5491122334455", "profile": {"name": "Lucía"}}],
        "messages": [{"from": "5491122334455", "id": "wamid.X", "timestamp": "1", "type": "text",
                      "text": {"body": "a qué hora abren?"}}],
    }}]}],
}


def test_extraer_eventos():
    ev = extraer_eventos(PAYLOAD)
    assert ev == [{"tipo": "entrante", "cliente": "5491122334455", "nombre": "Lucía",
                   "texto": "a qué hora abren?", "msg_id": "wamid.X"}]


def test_estados_se_ignoran():
    p = {"entry": [{"changes": [{"field": "messages", "value": {"statuses": [{"status": "read"}]}}]}]}
    assert extraer_eventos(p) == []


def test_eco():
    p = {"entry": [{"changes": [{"field": "smb_message_echoes", "value": {"message_echoes": [
        {"from": "54911000", "to": "5491122334455", "id": "e1", "type": "text", "text": {"body": "hola"}}]}}]}]}
    assert extraer_eventos(p)[0]["tipo"] == "eco"


def test_firma():
    cuerpo = b'{"a":1}'
    firma = "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()
    assert verificar_firma(cuerpo, firma, "secreto")
    assert not verificar_firma(cuerpo, "sha256=00", "secreto")


def test_numero_argentina():
    assert numero_para_envio("5491122334455", True) == "541122334455"
    assert numero_para_envio("5491122334455", False) == "5491122334455"


# -------------------------------------------------------------------- app
def test_app_extremo_a_extremo(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("API_TOKEN", "tok")
    monkeypatch.setenv("WA_VERIFY_TOKEN", "verif")
    monkeypatch.setenv("WA_APP_SECRET", "sec")
    for m in ["app"]:
        sys.modules.pop(m, None)
    import app as modulo
    from fastapi.testclient import TestClient
    c = TestClient(modulo.app)

    r = c.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verif", "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"
    assert c.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "mal"}).status_code == 403

    cuerpo = json.dumps(PAYLOAD).encode()
    firma = "sha256=" + hmac.new(b"sec", cuerpo, hashlib.sha256).hexdigest()
    assert c.post("/webhook/whatsapp", content=cuerpo, headers={"X-Hub-Signature-256": "sha256=0"}).status_code == 401
    assert c.post("/webhook/whatsapp", content=cuerpo, headers={"X-Hub-Signature-256": firma,
                                                                "Content-Type": "application/json"}).status_code == 200
    hist = modulo.bot.conv.historial("whatsapp", "5491122334455")
    assert [h["direccion"] for h in hist][:2] == ["entrante", "saliente"]

    assert c.post("/v1/faq", json={"cliente": "d1", "texto": "hola"}).status_code == 401
    r = c.post("/v1/faq", json={"cliente": "d1", "texto": "dónde quedan?"}, headers={"Authorization": "Bearer tok"})
    assert "Av. Ejemplo 1234" in r.json()["mensajes"][0]
    r = c.post("/v1/faq", json={"cliente": "d2", "texto": "tienen ofertas?"}, headers={"Authorization": "Bearer tok"})
    assert "whatsapp.com/channel/" in r.json()["mensajes"][0]
    assert c.get("/v1/salud").json()["datos_a_confirmar"] == []


def test_app_bienvenida_con_lista_y_respaldo_en_texto(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setenv("DB_PATH", str(tmp_path / "app2.db"))
    monkeypatch.setenv("WA_TOKEN", "x")
    monkeypatch.setenv("WA_PHONE_NUMBER_ID", "1")
    sys.modules.pop("app", None)
    import app as modulo
    llamadas = []

    async def lista_ok(para, texto, boton, opciones, seccion=""):
        llamadas.append(("lista", [o["tema"] for o in opciones]))
        return True

    async def lista_falla(para, texto, boton, opciones, seccion=""):
        llamadas.append(("lista", None))
        return False

    async def texto(para, t):
        llamadas.append(("texto", t))
        return True

    monkeypatch.setattr(modulo.whatsapp, "enviar_texto", texto)
    monkeypatch.setattr(modulo.whatsapp, "enviar_lista", lista_ok)
    asyncio.run(modulo._atender_whatsapp([{"tipo": "entrante", "cliente": "549444", "texto": "hola", "msg_id": "a1"}]))
    assert llamadas == [("lista", ["sucursales", "horarios", "feriados", "pagos", "ofertas", "humano"])]

    llamadas.clear()
    monkeypatch.setattr(modulo.whatsapp, "enviar_lista", lista_falla)
    asyncio.run(modulo._atender_whatsapp([{"tipo": "entrante", "cliente": "549555", "texto": "hola", "msg_id": "a2"}]))
    assert llamadas[0] == ("lista", None) and llamadas[1][0] == "texto" and "1. Sucursales" in llamadas[1][1]

    llamadas.clear()
    asyncio.run(modulo._atender_whatsapp([{"tipo": "entrante", "cliente": "549666", "texto": "horarios", "msg_id": "a3"}]))
    assert llamadas[0][0] == "texto" and "Horarios" in llamadas[0][1]
