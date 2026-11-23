"""
LLM simulado para probar el harness sin servidor ni GPU.
Responde con el JSON correcto para las frases del banco de pruebas y de los ejemplos;
para cualquier otra frase devuelve una pregunta al comprador.
Con un LLM real (Ollama / vLLM) este archivo no se usa.
"""
import json
from extractor_pedidos import EJEMPLOS


def _item(desc, orig, cant, unidad, marca=None, variante=None, hist=False, conf=0.9):
    return {"descripcion_es": desc, "termino_original": orig, "cantidad": cant, "unidad": unidad, "marca": marca,
            "variante": variante, "usar_historial": hist, "confianza": conf}


def _pedido(idioma, texto_es, items, intencion="pedido", preguntas=None):
    return {"idioma": idioma, "texto_es": texto_es, "intencion": intencion, "items": items,
            "preguntas_al_cliente": preguntas or []}


RESPUESTAS = {e["usuario"]: e["json"] for e in EJEMPLOS}
RESPUESTAS.update({
    "Mandame 2 bultos de leche, la de siempre": _pedido("es", "Mandame 2 bultos de leche, la de siempre",
        [_item("leche", "leche", 2, "bulto", hist=True)]),
    "Necesito 5 bultos de yerba Taragüí y 2 de aceite": _pedido("es", "Necesito 5 bultos de yerba Taragüí y 2 de aceite",
        [_item("yerba mate", "yerba", 5, "bulto", marca="Taragüí"), _item("aceite", "aceite", 2, "bulto")]),
    "Quiero 1 pallet de Coca de 2,25": _pedido("es", "Quiero 1 pallet de Coca de 2,25",
        [_item("gaseosa cola", "Coca", 1, "pallet", marca="Coca-Cola", variante="2,25 L")]),
    "24 unidades de harina 000": _pedido("es", "24 unidades de harina 000",
        [_item("harina de trigo", "harina 000", 24, "unidad", variante="000")]),
    "要5托盘矿泉水": _pedido("zh", "Quiero 5 pallets de agua mineral",
        [_item("agua mineral", "矿泉水", 5, "pallet")]),
    "老样子，牛奶两件": _pedido("zh", "Lo de siempre, dos bultos de leche",
        [_item("leche", "牛奶", 2, "bulto", hist=True)]),
    "我要10件大米": _pedido("zh", "Quiero 10 bultos de arroz",
        [_item("arroz", "大米", 10, "bulto")]),
    "Mandame 10 bultos de aceite Cocinero": _pedido("es", "Mandame 10 bultos de aceite Cocinero",
        [_item("aceite", "aceite", 10, "bulto", marca="Cocinero")]),
})


def llm_simulado(mensajes: list) -> str:
    texto = mensajes[-1]["content"].strip()
    if texto.startswith("El JSON no cumple"):
        texto = mensajes[-3]["content"].strip()
    if texto in RESPUESTAS:
        return json.dumps(RESPUESTAS[texto], ensure_ascii=False)
    es_zh = any("一" <= c <= "鿿" for c in texto)
    return json.dumps(_pedido("zh" if es_zh else "es", texto, [], intencion="otro",
                              preguntas=["请再描述一下您要的商品。" if es_zh else "¿Me contás qué productos necesitás?"]),
                      ensure_ascii=False)
