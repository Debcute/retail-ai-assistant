"""
Respuesta al comprador en su idioma, armada con plantillas a partir de datos del ERP.
El LLM no escribe precios ni cantidades: así no puede inventarlos (regla de oro).
"""
from __future__ import annotations
from typing import List


def _m(x: float) -> str:
    """Formato argentino: 34.800"""
    return f"{x:,.0f}".replace(",", ".")

UNIDAD_ZH = {"unidad": "个", "bulto": "件", "pallet": "托盘", "caja": "箱", "pack": "包", None: ""}
TXT = {
    "es": {"intro": "Encontré estas opciones:", "item": "Para «{t}»:", "sin": "No encontré «{t}» en el catálogo. ¿Me lo describís de otra forma?",
           "stock": " (sin stock suficiente)", "pie": "Respondé con el número de cada opción (por ejemplo: 1A, 2B) para confirmar.",
           "conf": "Pedido {id} confirmado. Total: $ {total}."},
    "zh": {"intro": "为您找到以下选项：", "item": "「{t}」：", "sin": "目录中没有找到「{t}」，可以换个说法吗？",
           "stock": "（库存不足）", "pie": "请回复每项的选项编号（例如：1A、2B）以确认。",
           "conf": "订单 {id} 已确认。总计：$ {total}。"},
}


def _cant(o, idioma):
    if o.cantidad_pedida is None:
        return ""
    c = f"{o.cantidad_pedida:g}"
    if idioma == "zh":
        return f"{c}{UNIDAD_ZH.get(o.unidad, '')} · "
    u = o.unidad or "unidad"
    return f"{c} {u}{'s' if o.cantidad_pedida != 1 and not u.endswith('s') else ''} · "


def redactar_opciones(idioma: str, items, opciones_por_item: List[list], preguntas: List[str]) -> str:
    t = TXT["zh" if idioma == "zh" else "es"]
    lineas = [t["intro"]]
    for n, (item, opciones) in enumerate(zip(items, opciones_por_item), start=1):
        if not opciones:
            lineas.append(t["sin"].format(t=item.termino_original)); continue
        lineas.append(f"{n}. " + t["item"].format(t=item.termino_original))
        for letra, o in zip("ABC", opciones):
            sub = f" = $ {_m(o.subtotal)}" if o.subtotal is not None else ""
            uds = f" ({o.unidades_totales} u.)" if o.unidades_totales and o.unidad not in (None, "unidad") else ""
            lineas.append(f"   {n}{letra}) {o.descripcion} · {_cant(o, idioma)}$ {_m(o.precio_unidad)}/u.{uds}{sub}"
                          + ("" if o.stock_ok else t["stock"]))
    lineas += preguntas
    lineas.append(t["pie"])
    return "\n".join(lineas)


def redactar_confirmacion(idioma: str, pedido_id: str, total: float) -> str:
    return TXT["zh" if idioma == "zh" else "es"]["conf"].format(id=pedido_id, total=_m(total))
