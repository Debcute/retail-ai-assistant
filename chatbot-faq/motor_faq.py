"""
Motor de preguntas frecuentes · SuperMayorista
=========================================

Lógica pura, sin canal ni base de datos: recibe un texto y devuelve qué
responder. Los datos salen de faq.yaml.

    motor = MotorFAQ.desde_archivo("faq.yaml")
    r = motor.responder("dónde quedan y a qué hora abren?")
    r.mensajes   -> ["📍 Nuestras sucursales: ...", "⏰ Horarios ..."]
    r.temas      -> ["sucursales", "horarios"]
    r.pendiente  -> True si una persona tiene que responder después
    r.pedir_humano -> True si el cliente pidió hablar con alguien
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import yaml

MARCA_PENDIENTE = "[a confirmar]"
TEMAS_FAQ = ["sucursales", "horarios", "feriados", "pagos", "ofertas", "humano"]


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes, sin signos. Deja espacios al inicio y al final."""
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^\w\s]", " ", t)
    return " " + re.sub(r"\s+", " ", t).strip() + " "


def _patron(palabras: List[str]) -> re.Pattern:
    partes = [r"\b" + re.escape(normalizar(p).strip()) for p in palabras]
    return re.compile("|".join(partes))


@dataclass
class Resultado:
    mensajes: List[str]
    temas: List[str] = field(default_factory=list)
    tipo: str = "faq"            # faq | bienvenida | gracias | automatica | humano
    pendiente: bool = False      # una persona tiene que responder
    pedir_humano: bool = False   # pausar el bot con este cliente


class MotorFAQ:
    def __init__(self, datos: Dict):
        self.datos = datos
        self.r: Dict[str, str] = {k: v.strip() for k, v in datos["respuestas"].items()}
        self.menu: Dict[str, str] = {str(k): v for k, v in datos.get("menu", {}).items()}
        self.patrones = {tema: _patron(pal) for tema, pal in datos["palabras_clave"].items()}
        self.p_saludo = _patron(datos.get("saludos", []))
        self.p_gracias = _patron(datos.get("agradecimientos", []))
        self.config = datos.get("config", {})
        # Menú de bienvenida como mensaje de lista (solo WhatsApp). Vacío = solo texto.
        self.menu_lista: Dict = datos.get("menu_lista") or {}

    @classmethod
    def desde_archivo(cls, ruta: str | Path) -> "MotorFAQ":
        with open(ruta, encoding="utf-8") as f:
            return cls(yaml.safe_load(f))

    # ---------------------------------------------------------------- datos
    def tiene_pendiente(self, tema: str) -> bool:
        return MARCA_PENDIENTE in self.r.get(tema, "")

    def datos_pendientes(self) -> List[str]:
        return [t for t in TEMAS_FAQ if self.tiene_pendiente(t)]

    def bloque_enviable(self, tema: str) -> str:
        """
        Texto del tema sin las líneas que dicen [a confirmar].
        La primera línea es el título. Si no queda ninguna línea con datos,
        devuelve "" (todo el tema está sin confirmar).
        """
        lineas = self.r.get(tema, "").splitlines()
        if not lineas:
            return ""
        titulo, cuerpo = lineas[0], lineas[1:]
        if not cuerpo:  # respuesta de una sola línea
            return "" if MARCA_PENDIENTE in titulo else titulo
        utiles = [l for l in cuerpo if MARCA_PENDIENTE not in l]
        if not any(l.strip() for l in utiles):
            return ""
        return "\n".join([titulo] + utiles).strip()

    def respuesta_automatica(self) -> str:
        bloques = [b for b in (self.bloque_enviable(t) for t in self.datos.get("informacion_util", [])) if b]
        plantilla = self.datos["respuesta_automatica"].rstrip()
        if bloques:
            return plantilla.replace("{informacion_util}", "\n\n".join(bloques)).strip()
        # Sin datos confirmados: se corta el texto antes de "Mientras tanto".
        corte = plantilla.find("Mientras tanto")
        return (plantilla[:corte] if corte > 0 else plantilla.replace("{informacion_util}", "")).strip()

    # ------------------------------------------------------------ detección
    def detectar_temas(self, texto: str) -> List[str]:
        limpio = texto.strip()
        if limpio in self.menu:
            return [self.menu[limpio]]
        t = normalizar(texto)
        return [tema for tema in TEMAS_FAQ if tema in self.patrones and self.patrones[tema].search(t)]

    # ------------------------------------------------------------ respuesta
    def responder(self, texto: str) -> Resultado:
        temas = self.detectar_temas(texto)
        t = normalizar(texto)

        if "humano" in temas:
            return Resultado([self.r["humano"]], ["humano"], "humano", pendiente=True, pedir_humano=True)

        if not temas:
            if self.p_saludo.search(t) and len(t.split()) <= 4:
                return Resultado([self.r["bienvenida"]], [], "bienvenida")
            if self.p_gracias.search(t) and len(t.split()) <= 4:
                return Resultado([self.r["gracias"]], [], "gracias")
            # No entendió: mensaje automático acordado y queda para una persona.
            return Resultado([self.respuesta_automatica()], [], "automatica", pendiente=True)

        mensajes: List[str] = []
        pendiente = False      # una persona tiene que completar algo
        sin_datos = False      # hay un tema sin ningún dato confirmado
        for tema in temas:
            bloque = self.bloque_enviable(tema)
            if self.tiene_pendiente(tema):
                pendiente = True
            if bloque:
                mensajes.append(bloque)
            else:
                sin_datos = True
        if sin_datos:
            mensajes.append(self.r["dato_pendiente"])
        return Resultado(mensajes, temas, "faq", pendiente=pendiente)


if __name__ == "__main__":
    import sys
    m = MotorFAQ.desde_archivo(Path(__file__).with_name("faq.yaml"))
    print("Datos a confirmar:", ", ".join(m.datos_pendientes()) or "ninguno")
    for msg in (sys.argv[1:] or ["hola", "dónde quedan y a qué hora abren?", "aceptan tarjeta?", "tienen arroz?"]):
        r = m.responder(msg)
        print(f"\n> {msg}\n[{r.tipo} {r.temas} pendiente={r.pendiente}]")
        print("\n---\n".join(r.mensajes))
