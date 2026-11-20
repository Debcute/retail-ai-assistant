"""
Módulo IA · SuperMayorista — Componentes de contexto y aprendizaje
============================================================

El LLM no se re-entrena: "aprende" porque en cada pedido le armamos un contexto
con lo que ya sabemos y fue aprobado. Ese contexto se arma con 5 componentes:

  C1  Reglas fijas          prompt de sistema (extractor_pedidos.PROMPT_SISTEMA)
  C2  Perfil del comprador  idioma, marcas preferidas, sustituciones aceptadas/rechazadas
  C3  Glosario aprobado     términos del comprador → término del catálogo (top-k por similitud)
  C4  Ejemplos aprobados    pedidos reales ya corregidos (top-3 más parecidos → few-shot dinámico)
  C5  Conversación actual   últimos turnos de la sesión

Y un ciclo de aprendizaje:
  evento (elección / corrección / rechazo) → regla o revisión humana → se guarda → se usa en C2-C4

Persistencia sugerida: PostgreSQL + pgvector (ver SQL_ESQUEMA).
Requisitos: pip install pydantic
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Esquema de base de datos (PostgreSQL + pgvector)
# ---------------------------------------------------------------------------
SQL_ESQUEMA = """
CREATE EXTENSION IF NOT EXISTS vector;

-- C2 · Perfil del comprador (resumen que va al prompt)
CREATE TABLE perfil_comprador (
  comprador_id      TEXT PRIMARY KEY,          -- mismo ID en el ERP y en el portal B2B
  idioma            TEXT DEFAULT 'es',
  actualizado       TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE preferencia (                      -- marca/variante preferida por categoría
  comprador_id      TEXT REFERENCES perfil_comprador,
  categoria         TEXT,                      -- ej: 'leche'
  sku               TEXT,                      -- SKU del ERP
  descripcion       TEXT,                      -- ej: 'Leche entera La Serenísima 1 L caja x12'
  veces_elegido     INT DEFAULT 0,
  estado            TEXT DEFAULT 'candidata',  -- candidata | aprobada | revocada
  PRIMARY KEY (comprador_id, categoria, sku)
);

CREATE TABLE sustitucion (                     -- reemplazos aceptados o rechazados
  comprador_id      TEXT, sku_pedido TEXT, sku_ofrecido TEXT,
  aceptada          BOOLEAN, fecha TIMESTAMPTZ DEFAULT now()
);

-- C3 · Glosario aprobado (global, no por comprador)
CREATE TABLE glosario (
  termino           TEXT PRIMARY KEY,          -- ej: '可乐', 'la coca', 'harina triple cero'
  termino_catalogo  TEXT NOT NULL,             -- ej: 'gaseosa cola'
  embedding         vector(1024),
  estado            TEXT DEFAULT 'candidata',
  aprobado_por      TEXT
);

-- C4 · Ejemplos aprobados (pedidos reales con su JSON correcto)
CREATE TABLE ejemplo (
  id                SERIAL PRIMARY KEY,
  mensaje           TEXT NOT NULL,
  json_correcto     JSONB NOT NULL,
  idioma            TEXT,
  embedding         vector(1024),
  estado            TEXT DEFAULT 'candidata',
  origen            TEXT                       -- 'correccion_operador' | 'eleccion_cliente'
);

-- Registro de todo lo que pasa (fuente para aprender y auditar)
CREATE TABLE evento (
  id                SERIAL PRIMARY KEY,
  comprador_id      TEXT, tipo TEXT,           -- eleccion | correccion | rechazo
  mensaje           TEXT, json_llm JSONB, json_final JSONB,
  fecha             TIMESTAMPTZ DEFAULT now()
);
"""

# ---------------------------------------------------------------------------
# Presupuesto de tokens por componente (para que el prompt no crezca sin control)
# ---------------------------------------------------------------------------
PRESUPUESTO = {"perfil": 300, "glosario": 300, "ejemplos": 1200, "conversacion": 600}
MAX_GLOSARIO, MAX_EJEMPLOS, MAX_TURNOS = 10, 3, 6
UMBRAL_APRENDER = 3  # veces que el cliente elige lo mismo antes de aprobarlo solo


def tokens_aprox(texto: str) -> int:
    """Estimación rápida: ~1 token por carácter chino, ~4 caracteres por token en castellano."""
    chinos = sum(1 for c in texto if "一" <= c <= "鿿")
    return chinos + (len(texto) - chinos) // 4


def recortar(lineas: List[str], max_tokens: int) -> List[str]:
    salida, total = [], 0
    for l in lineas:
        t = tokens_aprox(l)
        if total + t > max_tokens:
            break
        salida.append(l)
        total += t
    return salida


# ---------------------------------------------------------------------------
# Estructuras en memoria (en producción salen de las tablas de arriba)
# ---------------------------------------------------------------------------
@dataclass
class Perfil:
    comprador_id: str
    idioma: str = "es"
    preferencias: Dict[str, str] = field(default_factory=dict)        # categoria -> descripción SKU aprobado
    sustituciones_ok: List[str] = field(default_factory=list)
    sustituciones_no: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Armado del contexto (C2 + C3 + C4 + C5) para cada mensaje
# ---------------------------------------------------------------------------
def componente_perfil(p: Perfil) -> str:
    lineas = [f"Comprador {p.comprador_id} · idioma habitual: {p.idioma}"]
    lineas += [f"- Para '{cat}' suele comprar: {desc}" for cat, desc in p.preferencias.items()]
    lineas += [f"- Acepta como reemplazo: {s}" for s in p.sustituciones_ok]
    lineas += [f"- NO acepta como reemplazo: {s}" for s in p.sustituciones_no]
    return "\n".join(recortar(lineas, PRESUPUESTO["perfil"]))


def componente_glosario(hits: List[tuple]) -> str:
    """hits = [(termino, termino_catalogo)] ya ordenados por similitud (pgvector)."""
    lineas = [f"- {t} → {c}" for t, c in hits[:MAX_GLOSARIO]]
    return "\n".join(recortar(lineas, PRESUPUESTO["glosario"]))


def armar_contexto(perfil: Perfil, glosario_hits: List[tuple], ejemplos_hits: List[dict],
                   conversacion: List[dict], mensaje: str, prompt_sistema: str) -> List[dict]:
    """Devuelve la lista de mensajes lista para enviar al LLM."""
    sistema = prompt_sistema
    sistema += "\n\n## Perfil del comprador (usalo solo si el pedido lo necesita)\n" + componente_perfil(perfil)
    g = componente_glosario(glosario_hits)
    if g:
        sistema += "\n\n## Glosario aprobado (prioridad sobre tu interpretación)\n" + g

    mensajes = [{"role": "system", "content": sistema}]

    # C4 · few-shot dinámico: los ejemplos aprobados más parecidos al mensaje
    usados = 0
    for ej in ejemplos_hits[:MAX_EJEMPLOS]:
        par = [{"role": "user", "content": ej["mensaje"]},
               {"role": "assistant", "content": ej["json_correcto"]}]
        costo = sum(tokens_aprox(m["content"]) for m in par)
        if usados + costo > PRESUPUESTO["ejemplos"]:
            break
        mensajes += par
        usados += costo

    # C5 · últimos turnos de la conversación actual
    turnos = conversacion[-MAX_TURNOS:]
    while turnos and sum(tokens_aprox(t["content"]) for t in turnos) > PRESUPUESTO["conversacion"]:
        turnos = turnos[1:]
    mensajes += turnos

    mensajes.append({"role": "user", "content": mensaje})
    return mensajes


# ---------------------------------------------------------------------------
# Ciclo de aprendizaje
# ---------------------------------------------------------------------------
def aprender_de_elecciones(elecciones: List[tuple], perfil: Perfil) -> List[str]:
    """
    elecciones = [(categoria, descripcion_sku_elegido)] del historial de eventos.
    Regla automática: si eligió el mismo producto UMBRAL_APRENDER veces en una categoría,
    pasa a preferencia aprobada. Devuelve lo aprendido (para log / revisión).
    """
    aprendido = []
    conteo = Counter(elecciones)
    for (cat, desc), n in conteo.items():
        if n >= UMBRAL_APRENDER and perfil.preferencias.get(cat) != desc:
            perfil.preferencias[cat] = desc
            aprendido.append(f"{cat} → {desc} ({n} veces)")
    return aprendido


def registrar_correccion(mensaje: str, json_llm: str, json_final: str) -> Optional[dict]:
    """
    Cuando un operador corrige la interpretación, nace un ejemplo candidato.
    Entra al few-shot (C4) recién cuando alguien lo aprueba.
    """
    if json_llm.strip() == json_final.strip():
        return None
    return {"mensaje": mensaje, "json_correcto": json_final,
            "estado": "candidata", "origen": "correccion_operador"}
