"""
Motor de opciones: con los candidatos del modelo semántico, el historial del comprador y
el stock real, arma hasta 3 opciones ordenadas para que el comprador elija.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import List, Optional


@dataclass
class Opcion:
    sku: str
    descripcion: str
    cantidad_pedida: Optional[float]
    unidad: Optional[str]
    unidades_totales: Optional[int]
    precio_unidad: float
    subtotal: Optional[float]
    stock_ok: bool
    motivo: str

    def dict(self):
        return asdict(self)


def armar_opciones(item, candidatos: List[dict], historial: List[dict], erp, semantico,
                   preferencias: dict, no_acepta: List[str], maximo: int = 3) -> List[Opcion]:
    skus_historial = [h["sku"] for h in historial]
    opciones = []
    for c in candidatos:
        if any(n.lower() in c["descripcion"].lower() for n in no_acepta):
            continue  # reemplazo que el comprador rechazó antes
        ps = erp.precio_stock(c["sku"])                    # precio y stock SIEMPRE desde el ERP
        unidades = semantico.a_unidades(item.cantidad, item.unidad, c)
        stock_ok = unidades is None or unidades <= ps["stock_unidades"]
        puntaje, motivos = c["score"], []
        if preferencias.get(c["categoria"]) == c["descripcion"]:
            puntaje += 0.6; motivos.append("su preferido")
        if c["sku"] in skus_historial:
            puntaje += 0.5 if item.usar_historial else 0.2
            motivos.append("lo compró antes")
        if not stock_ok:
            puntaje -= 1.0; motivos.append("stock insuficiente")
        subtotal = round(unidades * ps["precio_unidad"], 2) if unidades is not None else None
        opciones.append((puntaje, Opcion(c["sku"], c["descripcion"], item.cantidad, item.unidad, unidades,
                                         ps["precio_unidad"], subtotal, stock_ok,
                                         ", ".join(motivos) or "coincide con lo pedido")))
    opciones.sort(key=lambda t: -t[0])
    return [o for _, o in opciones[:maximo]]
