"""
Harness del Módulo IA · capa de IA para supermercados mayoristas
================================================================

Es el código que rodea al LLM y hace que el flujo funcione de punta a punta:

  mensaje ─► registro ─► contexto (memoria) ─► LLM extrae pedido ─► validación
          ─► modelo semántico (sinónimos + unidad/bulto/pallet) ─► ERP (precio y stock)
          ─► motor de opciones ─► respuesta en ES / 中文 ─► confirmación ─► alta en el ERP
          ─► aprendizaje (preferencias)

Piezas intercambiables (misma interfaz):
  - llm:       llm_simulado  →  extractor_pedidos.llamar_llm (Ollama / vLLM)
  - erp:       ErpMock       →  conector real del integrador
  - búsqueda:  difflib       →  embeddings + pgvector
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from pydantic import ValidationError

import extractor_pedidos as ext
import memoria_contexto as mem
from erp_mock import ErpMock
from modelo_semantico import ModeloSemantico
from motor_opciones import armar_opciones
from respuestas import redactar_confirmacion, redactar_opciones

LOG = Path(os.getenv("HARNESS_LOG", "registro_eventos.jsonl"))


@dataclass
class Sesion:
    comprador_id: str
    idioma: str = "es"
    conversacion: List[dict] = field(default_factory=list)
    pendiente: Optional[dict] = None          # pedido interpretado + opciones ofrecidas, esperando confirmación


@dataclass
class Resultado:
    texto: str
    pedido: Optional[dict] = None
    opciones: Optional[List[List[dict]]] = None
    pedido_erp: Optional[str] = None
    tiempos_ms: Dict[str, int] = field(default_factory=dict)


class Harness:
    def __init__(self, llm: Callable[[list], str], erp=None, glosario_aprobado: Optional[Dict[str, str]] = None):
        self.llm = llm
        self.erp = erp or ErpMock()
        self.glosario = glosario_aprobado or {}
        self.semantico = ModeloSemantico(self.erp, self.glosario)
        self.sesiones: Dict[str, Sesion] = {}
        self.perfiles: Dict[str, mem.Perfil] = {}
        self.elecciones: Dict[str, List[tuple]] = {}

    # ---------------- registro (fuente para aprender y auditar) ----------------
    def _registrar(self, comprador_id: str, tipo: str, **datos):
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "comprador_id": comprador_id,
                                "tipo": tipo, **datos}, ensure_ascii=False, default=str) + "\n")

    def _perfil(self, cid: str) -> mem.Perfil:
        return self.perfiles.setdefault(cid, mem.Perfil(cid))

    # ---------------- 1. interpretar el mensaje ----------------
    def _extraer(self, sesion: Sesion, texto: str) -> ext.Pedido:
        perfil = self._perfil(sesion.comprador_id)
        sistema = ext.PROMPT_SISTEMA + "\nEsquema JSON:\n" + json.dumps(ext.SCHEMA, ensure_ascii=False)
        ejemplos = [{"mensaje": e["usuario"], "json_correcto": json.dumps(e["json"], ensure_ascii=False)}
                    for e in ext.EJEMPLOS]
        glosario_hits = list(self.glosario.items())
        mensajes = mem.armar_contexto(perfil, glosario_hits, ejemplos, sesion.conversacion, texto, sistema)
        error = None
        for _ in range(2):                                     # validación + 1 reintento
            crudo = self.llm(mensajes)
            try:
                return ext.Pedido.model_validate_json(crudo)
            except ValidationError as e:
                error = e
                mensajes += [{"role": "assistant", "content": crudo},
                             {"role": "user", "content": f"El JSON no cumple el esquema. Errores: {e}. Devolvé solo el JSON corregido."}]
        raise ValueError(f"Respuesta inválida del LLM: {error}")

    # ---------------- 2. procesar un mensaje del comprador ----------------
    def procesar(self, comprador_id: str, texto: str, canal: str = "portal") -> Resultado:
        t0 = time.perf_counter(); tiempos = {}
        sesion = self.sesiones.setdefault(comprador_id, Sesion(comprador_id))
        self._registrar(comprador_id, "mensaje", canal=canal, texto=texto)

        pedido = self._extraer(sesion, texto)
        tiempos["llm"] = int((time.perf_counter() - t0) * 1000)
        sesion.idioma = pedido.idioma if pedido.idioma != "otro" else sesion.idioma
        perfil = self._perfil(comprador_id); perfil.idioma = sesion.idioma

        t1 = time.perf_counter()
        historial = self.erp.historial(comprador_id)
        opciones_por_item = []
        for item in pedido.items:
            candidatos = self.semantico.buscar(item.descripcion_es, item.termino_original, item.marca, item.variante)
            opciones_por_item.append(armar_opciones(item, candidatos, historial, self.erp, self.semantico,
                                                    perfil.preferencias, perfil.sustituciones_no))
        tiempos["erp_y_opciones"] = int((time.perf_counter() - t1) * 1000)

        self._verificar_regla_de_oro(opciones_por_item)
        texto_resp = redactar_opciones(sesion.idioma, pedido.items, opciones_por_item, pedido.preguntas_al_cliente)
        sesion.pendiente = {"pedido": pedido.model_dump(), "opciones": [[o.dict() for o in ops] for ops in opciones_por_item]}
        sesion.conversacion += [{"role": "user", "content": texto}, {"role": "assistant", "content": texto_resp}]
        tiempos["total"] = int((time.perf_counter() - t0) * 1000)
        self._registrar(comprador_id, "interpretacion", pedido=sesion.pendiente["pedido"],
                        opciones=sesion.pendiente["opciones"], tiempos_ms=tiempos)
        return Resultado(texto_resp, sesion.pendiente["pedido"], sesion.pendiente["opciones"], tiempos_ms=tiempos)

    def _verificar_regla_de_oro(self, opciones_por_item):
        """Ningún precio ni SKU puede salir de otro lado que no sea el ERP."""
        for ops in opciones_por_item:
            for o in ops:
                real = self.erp.precio_stock(o.sku)            # falla si el SKU no existe
                assert o.precio_unidad == real["precio_unidad"], f"Precio de {o.sku} no coincide con el ERP"

    # ---------------- 3. confirmación ----------------
    def confirmar(self, comprador_id: str, eleccion: str) -> Resultado:
        """eleccion: texto tipo '1A, 2B'. Graba el pedido en el ERP y aprende de la elección."""
        sesion = self.sesiones[comprador_id]
        if not sesion.pendiente:
            return Resultado("No hay un pedido pendiente de confirmar.")
        lineas, total = [], 0.0
        for token in [t.strip().upper() for t in eleccion.replace(" ", ",").split(",") if t.strip()]:
            n, letra = int(token[:-1]) - 1, "ABC".index(token[-1])
            o = sesion.pendiente["opciones"][n][letra]
            if not o["stock_ok"] or o["unidades_totales"] is None:
                return Resultado(f"La opción {token} no se puede confirmar (stock o cantidad). Elegí otra.")
            lineas.append({"sku": o["sku"], "unidades": o["unidades_totales"], "precio_unidad": o["precio_unidad"]})
            total += o["subtotal"]
            cat = self.erp.producto(o["sku"])["categoria"]
            self.elecciones.setdefault(comprador_id, []).append((cat, o["descripcion"]))
            # si eligió algo distinto de la opción A, la A queda como reemplazo no aceptado
            if letra > 0:
                rechazada = sesion.pendiente["opciones"][n][0]["descripcion"]
                self._registrar(comprador_id, "sustitucion_rechazada", ofrecido=rechazada, elegido=o["descripcion"])
        pid = self.erp.alta_pedido(comprador_id, lineas)
        aprendido = mem.aprender_de_elecciones(self.elecciones[comprador_id], self._perfil(comprador_id))
        self._registrar(comprador_id, "confirmacion", pedido_erp=pid, lineas=lineas, total=total, aprendido=aprendido)
        sesion.pendiente = None
        return Resultado(redactar_confirmacion(sesion.idioma, pid, total), pedido_erp=pid)


def crear_harness(modo: Optional[str] = None, **kw) -> Harness:
    """modo 'simulado' (por defecto, sin servidor) u 'ollama' / 'vllm' (LLM real)."""
    modo = modo or os.getenv("HARNESS_LLM", "simulado")
    if modo == "simulado":
        from llm_simulado import llm_simulado
        return Harness(llm_simulado, **kw)
    ext.BACKEND = modo
    return Harness(ext.llamar_llm, **kw)


if __name__ == "__main__":
    h = crear_harness()
    for cid, msg in [("C-1024", "老样子，牛奶两件"), ("C-2048", "Necesito 5 bultos de yerba Taragüí y 2 de aceite")]:
        r = h.procesar(cid, msg)
        print(f"\n[{cid}] {msg}\n{r.texto}\n(tiempos ms: {r.tiempos_ms})")
        print(h.confirmar(cid, "1A" if cid == "C-1024" else "1A, 2A").texto)
