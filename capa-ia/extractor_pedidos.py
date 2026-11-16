"""
Módulo IA · SuperMayorista — Extractor de pedidos estructurados
=========================================================

Recibe el mensaje libre del comprador (castellano o chino mandarín) y devuelve
el pedido estructurado en JSON, validado, listo para buscar en el catálogo del ERP.

    mensaje libre ──► LLM (Qwen) con prompt + JSON schema ──► validación ──► Pedido

Reglas:
- El LLM NO devuelve precios, stock ni SKUs: solo interpreta. El match con SKU
  lo hace después el buscador de catálogo contra el ERP.
- Si el JSON no valida, se reintenta una vez pasándole el error al modelo.

Requisitos:  pip install requests pydantic
Uso rápido:  python extractor_pedidos.py "我要两箱牛奶，和上次一样"
"""

from __future__ import annotations

import json
import os
import sys
from typing import List, Literal, Optional

import requests
from pydantic import BaseModel, Field, ValidationError

# ---------------------------------------------------------------------------
# 1. Configuración
# ---------------------------------------------------------------------------
BACKEND = os.getenv("LLM_BACKEND", "ollama")            # "ollama" (piloto) o "vllm" (producción)
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
VLLM_URL = os.getenv("VLLM_URL", "http://localhost:8000/v1/chat/completions")
MODELO = os.getenv("LLM_MODEL", "qwen3.5:35b-a3b")       # en vLLM: "Qwen/Qwen3.5-35B-A3B"
TIMEOUT_S = 60

# ---------------------------------------------------------------------------
# 2. Estructura del pedido (contrato entre el LLM y el resto del Módulo IA)
# ---------------------------------------------------------------------------
Unidad = Literal["unidad", "bulto", "pallet", "caja", "pack", "kg", "g", "l", "ml", "docena"]


class ItemPedido(BaseModel):
    descripcion_es: str = Field(description="Producto en castellano, genérico y normalizado. Ej: 'leche entera'")
    termino_original: str = Field(description="Cómo lo escribió el comprador, en su idioma")
    cantidad: Optional[float] = Field(None, description="Cantidad pedida; null si no la dijo")
    unidad: Optional[Unidad] = Field(None, description="Unidad de venta tal como la pidió (unidad, bulto, pallet...); null si no la dijo")
    marca: Optional[str] = Field(None, description="Marca mencionada; null si no la dijo")
    variante: Optional[str] = Field(None, description="Tamaño, sabor, presentación. Ej: '2,25 L', 'descremada'")
    usar_historial: bool = Field(description="true si dijo 'lo de siempre', 'como la otra vez', '和上次一样', etc.")
    confianza: float = Field(ge=0, le=1, description="Qué tan seguro está el modelo de la interpretación")


class Pedido(BaseModel):
    idioma: Literal["es", "zh", "otro"]
    texto_es: str = Field(description="Traducción fiel del mensaje al castellano (para logs y auditoría)")
    intencion: Literal["pedido", "agregar", "quitar", "consulta", "confirmar", "cancelar", "otro"]
    items: List[ItemPedido]
    preguntas_al_cliente: List[str] = Field(
        default_factory=list,
        description="Datos que faltan para completar el pedido, redactados en el idioma del comprador",
    )


SCHEMA = Pedido.model_json_schema()

# ---------------------------------------------------------------------------
# 3. Prompt de sistema + ejemplos (few-shot)
# ---------------------------------------------------------------------------
PROMPT_SISTEMA = """Sos el intérprete de pedidos de SuperMayorista, un supermercado mayorista de Argentina.
Los compradores escriben en castellano rioplatense o en chino mandarín.

Tu única tarea: convertir el mensaje en un JSON que cumpla EXACTAMENTE el esquema indicado.

Reglas:
1. Detectá el idioma ("es", "zh" u "otro") y traducí el mensaje completo al castellano en "texto_es".
2. "descripcion_es" siempre en castellano, genérica y sin marca (la marca va en "marca").
3. Nunca inventes precios, stock, códigos ni SKUs. No los incluyas.
4. Si no dijo cantidad, unidad o marca, dejalos en null. No adivines.
5. Si dice "lo de siempre", "como la otra vez", "和上次一样", "老样子" → usar_historial = true.
6. Si algo es ambiguo, agregá una pregunta corta en "preguntas_al_cliente", en el idioma del comprador.
7. Unidades de venta: unidad, bulto o pallet son las principales. Respetá la que dijo el comprador y NO conviertas
   (la conversión unidad/bulto/pallet la hace después el modelo semántico con los datos del ERP).
   Equivalencias: 托盘 / 卡板 = pallet, 件 = bulto, 个 / 瓶 / 支 = unidad, 箱 = caja, 包 = pack,
   公斤 = kg, 升 = l, 打 = docena. "Fardo" o "bulto cerrado" = bulto. Si no queda claro si es unidad o bulto,
   dejá unidad en null y preguntá.
8. Respondé solo con el JSON, sin texto adicional.
"""

EJEMPLOS = [
    {
        "usuario": "Mandame 3 packs de Coca 2,25 y un bulto de harina 000",
        "json": {
            "idioma": "es", "texto_es": "Mandame 3 packs de Coca 2,25 y un bulto de harina 000",
            "intencion": "pedido",
            "items": [
                {"descripcion_es": "gaseosa cola", "termino_original": "Coca 2,25", "cantidad": 3,
                 "unidad": "pack", "marca": "Coca-Cola", "variante": "2,25 L",
                 "usar_historial": False, "confianza": 0.95},
                {"descripcion_es": "harina de trigo", "termino_original": "harina 000", "cantidad": 1,
                 "unidad": "bulto", "marca": None, "variante": "000",
                 "usar_historial": False, "confianza": 0.9},
            ],
            "preguntas_al_cliente": [],
        },
    },
    {
        "usuario": "我要两箱牛奶，和上次一样",
        "json": {
            "idioma": "zh", "texto_es": "Quiero dos cajas de leche, igual que la vez anterior",
            "intencion": "pedido",
            "items": [
                {"descripcion_es": "leche", "termino_original": "牛奶", "cantidad": 2,
                 "unidad": "caja", "marca": None, "variante": None,
                 "usar_historial": True, "confianza": 0.9},
            ],
            "preguntas_al_cliente": [],
        },
    },
    {
        "usuario": "再加一些米",
        "json": {
            "idioma": "zh", "texto_es": "Agregá un poco de arroz",
            "intencion": "agregar",
            "items": [
                {"descripcion_es": "arroz", "termino_original": "米", "cantidad": None,
                 "unidad": None, "marca": None, "variante": None,
                 "usar_historial": False, "confianza": 0.8},
            ],
            "preguntas_al_cliente": ["请问要多少米？要几公斤或几包？"],
        },
    },
    {
        "usuario": "Necesito 1 pallet de agua mineral y 3 bultos de yerba, y 6 unidades de aceite",
        "json": {
            "idioma": "es", "texto_es": "Necesito 1 pallet de agua mineral y 3 bultos de yerba, y 6 unidades de aceite",
            "intencion": "pedido",
            "items": [
                {"descripcion_es": "agua mineral", "termino_original": "agua mineral", "cantidad": 1,
                 "unidad": "pallet", "marca": None, "variante": None, "usar_historial": False, "confianza": 0.9},
                {"descripcion_es": "yerba mate", "termino_original": "yerba", "cantidad": 3,
                 "unidad": "bulto", "marca": None, "variante": None, "usar_historial": False, "confianza": 0.9},
                {"descripcion_es": "aceite", "termino_original": "aceite", "cantidad": 6,
                 "unidad": "unidad", "marca": None, "variante": None, "usar_historial": False, "confianza": 0.85},
            ],
            "preguntas_al_cliente": [],
        },
    },
    {
        "usuario": "要两托盘可乐，三件大米",
        "json": {
            "idioma": "zh", "texto_es": "Quiero dos pallets de Coca-Cola y tres bultos de arroz",
            "intencion": "pedido",
            "items": [
                {"descripcion_es": "gaseosa cola", "termino_original": "可乐", "cantidad": 2,
                 "unidad": "pallet", "marca": "Coca-Cola", "variante": None, "usar_historial": False, "confianza": 0.9},
                {"descripcion_es": "arroz", "termino_original": "大米", "cantidad": 3,
                 "unidad": "bulto", "marca": None, "variante": None, "usar_historial": False, "confianza": 0.85},
            ],
            "preguntas_al_cliente": [],
        },
    },
]


def armar_mensajes(texto: str, glosario: Optional[dict] = None) -> list:
    """Arma la conversación: sistema + glosario aprobado + ejemplos + mensaje real."""
    sistema = PROMPT_SISTEMA + "\nEsquema JSON:\n" + json.dumps(SCHEMA, ensure_ascii=False)
    if glosario:  # sinónimos aprobados chino/jerga → término del catálogo
        sistema += "\n\nGlosario aprobado (usalo con prioridad):\n" + "\n".join(
            f"- {k} → {v}" for k, v in glosario.items()
        )
    mensajes = [{"role": "system", "content": sistema}]
    for ej in EJEMPLOS:
        mensajes.append({"role": "user", "content": ej["usuario"]})
        mensajes.append({"role": "assistant", "content": json.dumps(ej["json"], ensure_ascii=False)})
    mensajes.append({"role": "user", "content": texto})
    return mensajes


# ---------------------------------------------------------------------------
# 4. Llamada al LLM con salida estructurada forzada por el esquema
# ---------------------------------------------------------------------------
def llamar_llm(mensajes: list) -> str:
    if BACKEND == "ollama":
        body = {
            "model": MODELO,
            "messages": mensajes,
            "format": SCHEMA,          # Ollama restringe la salida a este JSON schema
            "think": False,            # sin "razonamiento": más rápido para extracción
            "stream": False,
            "options": {"temperature": 0},
        }
        r = requests.post(OLLAMA_URL, json=body, timeout=TIMEOUT_S)
        r.raise_for_status()
        return r.json()["message"]["content"]

    # vLLM (API compatible con OpenAI)
    body = {
        "model": MODELO,
        "messages": mensajes,
        "temperature": 0,
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "pedido", "schema": SCHEMA}},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    r = requests.post(VLLM_URL, json=body, timeout=TIMEOUT_S)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


# ---------------------------------------------------------------------------
# 5. Función principal: extraer + validar + reintentar una vez
# ---------------------------------------------------------------------------
def extraer_pedido(texto: str, glosario: Optional[dict] = None, llm=llamar_llm) -> Pedido:
    mensajes = armar_mensajes(texto, glosario)
    ultimo_error = None
    for _ in range(2):
        crudo = llm(mensajes)
        try:
            return Pedido.model_validate_json(crudo)
        except ValidationError as e:
            ultimo_error = e
            mensajes += [
                {"role": "assistant", "content": crudo},
                {"role": "user", "content": f"El JSON no cumple el esquema. Errores: {e}. "
                                            "Devolvé solo el JSON corregido."},
            ]
    raise ValueError(f"El LLM no devolvió un pedido válido: {ultimo_error}")


if __name__ == "__main__":
    texto = " ".join(sys.argv[1:]) or "我要两箱牛奶，和上次一样"
    pedido = extraer_pedido(texto, glosario={"可乐": "gaseosa cola", "面粉": "harina de trigo"})
    print(pedido.model_dump_json(indent=2))
