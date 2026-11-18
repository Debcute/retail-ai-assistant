"""
Modelo semántico: traduce lo que pidió el comprador a productos reales del ERP.

- Normaliza términos con sinónimos (castellano, chino, jerga) y el glosario aprobado.
- Busca candidatos en el catálogo por significado. Hoy: similitud de texto (difflib).
  En el servidor: embeddings + pgvector (misma interfaz, se cambia buscar()).
- Convierte unidad / bulto / pallet a unidades, con los factores de cada SKU en el ERP.
"""
from __future__ import annotations
from difflib import SequenceMatcher
from typing import Dict, List, Optional

SINONIMOS: Dict[str, str] = {
    "coca": "gaseosa cola", "coca cola": "gaseosa cola", "coca-cola": "gaseosa cola", "cola": "gaseosa cola",
    "可乐": "gaseosa cola", "可口可乐": "gaseosa cola", "百事": "gaseosa cola",
    "牛奶": "leche", "奶": "leche", "leche larga vida": "leche",
    "大米": "arroz", "米": "arroz",
    "yerba": "yerba mate", "马黛茶": "yerba mate",
    "矿泉水": "agua mineral", "agua": "agua mineral",
    "油": "aceite", "葵花油": "aceite", "aceite de girasol": "aceite",
    "面粉": "harina de trigo", "harina": "harina de trigo", "harina 000": "harina de trigo",
}

# Unidades que el comprador puede pedir y a qué equivalen en el ERP
UNIDADES_POR_BULTO = {"bulto", "caja", "pack"}   # caja y pack se tratan como bulto cerrado (a confirmar con el cliente)


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


class ModeloSemantico:
    def __init__(self, erp, glosario_aprobado: Optional[Dict[str, str]] = None):
        self.erp = erp
        self.sinonimos = {**SINONIMOS, **(glosario_aprobado or {})}

    def normalizar(self, texto: str) -> str:
        t = texto.strip().lower()
        return self.sinonimos.get(t, self.sinonimos.get(texto.strip(), t))

    def buscar(self, descripcion: str, termino_original: str = "", marca: Optional[str] = None,
               variante: Optional[str] = None, top: int = 5) -> List[dict]:
        """Devuelve productos candidatos con un puntaje de 0 a 1 (solo productos activos del ERP)."""
        consulta = self.normalizar(termino_original) if termino_original else ""
        consulta = consulta if consulta in {p["categoria"] for p in self.erp.catalogo()} else self.normalizar(descripcion)
        candidatos = []
        for p in self.erp.catalogo():
            score = max(_sim(consulta, p["categoria"]), _sim(consulta, p["descripcion"]) * 0.9)
            if marca:
                score += 0.25 if marca.lower() in p["marca"].lower() else -0.1
            if variante and variante.replace(" ", "").lower() in p["presentacion"].replace(" ", "").lower():
                score += 0.1
            if score >= 0.55:
                candidatos.append({**p, "score": round(min(score, 1.0), 3)})
        return sorted(candidatos, key=lambda c: -c["score"])[:top]

    @staticmethod
    def a_unidades(cantidad: Optional[float], unidad: Optional[str], producto: dict) -> Optional[int]:
        """Convierte lo pedido a unidades sueltas usando los factores del SKU."""
        if cantidad is None:
            return None
        if unidad in (None, "unidad"):
            return int(cantidad)
        if unidad in UNIDADES_POR_BULTO:
            return int(cantidad * producto["unidades_por_bulto"])
        if unidad == "pallet":
            return int(cantidad * producto["unidades_por_bulto"] * producto["bultos_por_pallet"])
        return None  # kg, l, docena, etc.: se resuelve con la presentación; queda para revisión humana
