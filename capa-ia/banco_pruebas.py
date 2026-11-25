"""
Banco de pruebas del harness: corre pedidos reales de ejemplo y mide si el Módulo IA
entiende bien (producto, cantidad, unidad) y ofrece el producto correcto primero.

  python banco_pruebas.py                   # con LLM simulado: prueba que el circuito funcione
  HARNESS_LLM=ollama python banco_pruebas.py # con el modelo real: mide la precisión de verdad

Para el piloto: reemplazar CASOS por los 50–100 pedidos reales que junte el cliente.
"""
import time
from harness import crear_harness

# (comprador, mensaje, [(categoría esperada, cantidad, unidad, unidades esperadas o None)], sku esperado primero o None)
CASOS = [
    ("C-2048", "Mandame 2 bultos de leche, la de siempre", [("leche", 2, "bulto", 24)], None),
    ("C-2048", "Necesito 5 bultos de yerba Taragüí y 2 de aceite", [("yerba mate", 5, "bulto", 50), ("aceite", 2, "bulto", 24)], "YER-002"),
    ("C-2048", "Quiero 1 pallet de Coca de 2,25", [("gaseosa cola", 1, "pallet", 640)], "GAS-001"),
    ("C-2048", "24 unidades de harina 000", [("harina de trigo", 24, "unidad", 24)], "HAR-001"),
    ("C-2048", "Necesito 1 pallet de agua mineral y 3 bultos de yerba, y 6 unidades de aceite",
     [("agua mineral", 1, "pallet", 600), ("yerba mate", 3, "bulto", 30), ("aceite", 6, "unidad", 6)], "AGU-001"),
    ("C-2048", "Mandame 10 bultos de aceite Cocinero", [("aceite", 10, "bulto", 120)], None),
    ("C-1024", "老样子，牛奶两件", [("leche", 2, "bulto", 24)], "LEC-001"),
    ("C-1024", "要两托盘可乐，三件大米", [("gaseosa cola", 2, "pallet", 1280), ("arroz", 3, "bulto", 30)], "GAS-001"),
    ("C-1024", "要5托盘矿泉水", [("agua mineral", 5, "pallet", 3000)], "AGU-001"),
    ("C-1024", "我要10件大米", [("arroz", 10, "bulto", 100)], "ARR-001"),
]


def correr(modo=None):
    h = crear_harness(modo)
    filas, ok_total, n_total, tiempos = [], 0, 0, []
    for cid, msg, esperados, sku_top in CASOS:
        t = time.perf_counter()
        r = h.procesar(cid, msg)
        tiempos.append(time.perf_counter() - t)
        items, ops = r.pedido["items"], r.opciones
        for i, (cat, cant, uni, uds) in enumerate(esperados):
            n_total += 1
            if i >= len(items) or not ops[i]:
                filas.append((msg, cat, "NO DETECTADO")); continue
            top = ops[i][0]
            chequeos = {
                "cantidad": items[i]["cantidad"] == cant,
                "unidad": items[i]["unidad"] == uni,
                "producto": h.erp.producto(top["sku"])["categoria"] == cat,
                "unidades": uds is None or top["unidades_totales"] == uds,
                "sku": not (sku_top and i == 0) or top["sku"] == sku_top,
            }
            fallos = [k for k, v in chequeos.items() if not v]
            ok_total += not fallos
            filas.append((msg, cat, "OK" if not fallos else "FALLA: " + ", ".join(fallos)
                          + ("" if top["stock_ok"] else " (sin stock)")))
    print(f"\n{'Mensaje':58} {'Producto':16} Resultado")
    for m, c, res in filas:
        print(f"{m[:56]:58} {c:16} {res}")
    print(f"\nAciertos: {ok_total}/{n_total} ({ok_total / n_total:.0%}) · "
          f"tiempo promedio por mensaje: {sum(tiempos) / len(tiempos):.2f} s")
    return ok_total, n_total


if __name__ == "__main__":
    correr()
