"""
ERP simulado (DATOS DE PRUEBA, no son precios ni stock reales).

Define la interfaz que el Módulo IA espera del ERP. Cuando el integrador habilite los accesos,
se reemplaza ErpMock por una clase ErpConector con los mismos métodos.
"""
from __future__ import annotations
from datetime import datetime
from typing import Dict, List

CATALOGO: List[dict] = [
    # sku, descripción, categoría, marca, presentación, unidades por bulto, bultos por pallet, precio por unidad, stock en unidades
    dict(sku="LEC-001", descripcion="Leche entera La Serenísima 1 L", categoria="leche", marca="La Serenísima", presentacion="1 L", unidades_por_bulto=12, bultos_por_pallet=60, precio_unidad=1450.0, stock_unidades=2400),
    dict(sku="LEC-002", descripcion="Leche descremada La Serenísima 1 L", categoria="leche", marca="La Serenísima", presentacion="1 L", unidades_por_bulto=12, bultos_por_pallet=60, precio_unidad=1480.0, stock_unidades=960),
    dict(sku="LEC-003", descripcion="Leche entera Sancor 1 L", categoria="leche", marca="Sancor", presentacion="1 L", unidades_por_bulto=12, bultos_por_pallet=60, precio_unidad=1390.0, stock_unidades=1200),
    dict(sku="GAS-001", descripcion="Gaseosa cola Coca-Cola 2,25 L", categoria="gaseosa cola", marca="Coca-Cola", presentacion="2,25 L", unidades_por_bulto=8, bultos_por_pallet=80, precio_unidad=2900.0, stock_unidades=3200),
    dict(sku="GAS-002", descripcion="Gaseosa cola Pepsi 2,25 L", categoria="gaseosa cola", marca="Pepsi", presentacion="2,25 L", unidades_por_bulto=8, bultos_por_pallet=80, precio_unidad=2500.0, stock_unidades=640),
    dict(sku="ARR-001", descripcion="Arroz largo fino Gallo 1 kg", categoria="arroz", marca="Gallo", presentacion="1 kg", unidades_por_bulto=10, bultos_por_pallet=100, precio_unidad=1700.0, stock_unidades=5000),
    dict(sku="ARR-002", descripcion="Arroz largo fino Molinos Ala 1 kg", categoria="arroz", marca="Molinos Ala", presentacion="1 kg", unidades_por_bulto=10, bultos_por_pallet=100, precio_unidad=1550.0, stock_unidades=1500),
    dict(sku="YER-001", descripcion="Yerba mate Playadito 1 kg", categoria="yerba mate", marca="Playadito", presentacion="1 kg", unidades_por_bulto=10, bultos_por_pallet=90, precio_unidad=4200.0, stock_unidades=900),
    dict(sku="YER-002", descripcion="Yerba mate Taragüí 1 kg", categoria="yerba mate", marca="Taragüí", presentacion="1 kg", unidades_por_bulto=10, bultos_por_pallet=90, precio_unidad=3900.0, stock_unidades=1800),
    dict(sku="AGU-001", descripcion="Agua mineral Villavicencio 2 L", categoria="agua mineral", marca="Villavicencio", presentacion="2 L", unidades_por_bulto=6, bultos_por_pallet=100, precio_unidad=1100.0, stock_unidades=6000),
    dict(sku="ACE-001", descripcion="Aceite de girasol Natura 1,5 L", categoria="aceite", marca="Natura", presentacion="1,5 L", unidades_por_bulto=12, bultos_por_pallet=50, precio_unidad=3600.0, stock_unidades=600),
    dict(sku="ACE-002", descripcion="Aceite de girasol Cocinero 1,5 L", categoria="aceite", marca="Cocinero", presentacion="1,5 L", unidades_por_bulto=12, bultos_por_pallet=50, precio_unidad=3300.0, stock_unidades=40),
    dict(sku="HAR-001", descripcion="Harina de trigo 000 Pureza 1 kg", categoria="harina de trigo", marca="Pureza", presentacion="000 1 kg", unidades_por_bulto=10, bultos_por_pallet=100, precio_unidad=950.0, stock_unidades=3000),
]

HISTORIAL: Dict[str, List[dict]] = {
    "C-1024": [  # comprador que escribe en chino
        dict(sku="LEC-001", unidades=24, fecha="2026-10-20"),
        dict(sku="ARR-001", unidades=50, fecha="2026-10-20"),
        dict(sku="GAS-001", unidades=640, fecha="2026-10-05"),
    ],
    "C-2048": [  # comprador que escribe en castellano
        dict(sku="YER-002", unidades=30, fecha="2026-10-28"),
        dict(sku="ACE-001", unidades=12, fecha="2026-10-28"),
    ],
}


class ErpMock:
    """Misma interfaz que tendrá el conector real (accesos 1 a 6 del documento de integración)."""

    def __init__(self):
        self._pedidos: List[dict] = []

    def catalogo(self) -> List[dict]:                       # acceso 1
        return CATALOGO

    def producto(self, sku: str) -> dict:
        return next(p for p in CATALOGO if p["sku"] == sku)

    def precio_stock(self, sku: str) -> dict:               # accesos 2 y 3
        p = self.producto(sku)
        return {"precio_unidad": p["precio_unidad"], "stock_unidades": p["stock_unidades"]}

    def historial(self, comprador_id: str) -> List[dict]:   # acceso 5
        return HISTORIAL.get(comprador_id, [])

    def alta_pedido(self, comprador_id: str, lineas: List[dict]) -> str:  # acceso 6
        pid = f"PED-{len(self._pedidos) + 1:05d}"
        self._pedidos.append({"id": pid, "comprador_id": comprador_id, "lineas": lineas,
                              "fecha": datetime.now().isoformat(timespec="seconds")})
        return pid
