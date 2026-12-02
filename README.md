# Retail AI Assistant

Dos proyectos de atención automatizada para un supermercado mayorista de Argentina. Los clientes escriben en castellano o en chino mandarín.

> **Datos ficticios.** El nombre del negocio (SuperMayorista), las direcciones, los enlaces, los compradores, los precios y el stock son de ejemplo. Los sistemas del cliente aparecen con nombres genéricos: **ERP** (catálogo, precios, stock y pedidos) y **portal B2B** (el chat donde compran los mayoristas).

## Proyectos

| Carpeta | Proyecto | Qué hace | Usa LLM |
|---|---|---|---|
| [`chatbot-faq/`](chatbot-faq/) | **Chatbot de preguntas frecuentes** | Responde por WhatsApp las consultas de clientes minoristas: sucursal, horarios, feriados, medios de cobro y ofertas. Si no entiende, deriva a una persona | No (palabras clave y textos fijos) |
| [`capa-ia/`](capa-ia/) | **Capa de IA para supermercados** | Convierte un pedido escrito libremente ("要两托盘可乐，三件大米", "mandame 2 bultos de leche, la de siempre") en opciones con precio y stock reales del ERP, confirma el pedido y aprende las preferencias del comprador | Sí (Qwen con Ollama o vLLM, solo para interpretar) |

```
Cliente minorista ─► WhatsApp ─► chatbot-faq ─► respuesta fija (o deriva a una persona)

Comprador mayorista ─► portal B2B ─► capa-ia ─► LLM interpreta el pedido
                                            ─► modelo semántico + ERP (precio y stock)
                                            ─► hasta 3 opciones ─► confirmación ─► pedido en el ERP
```

**Regla de oro de la capa de IA:** el LLM solo interpreta. Precios, stock y SKUs salen siempre del ERP. El harness lo verifica antes de responder.

## Sprints

| Sprint | Fechas | Proyecto | Entregable |
|---|---|---|---|
| 1 | 3 – 6 nov 2026 | Chatbot FAQ | Respuestas en `faq.yaml`, motor de temas, registro en SQLite, orquestador, simulador y pruebas |
| 2 | 9 – 13 nov 2026 | Chatbot FAQ | Canales WhatsApp Cloud API y Telegram, servicio web, Docker y manual |
| 3 | 16 – 20 nov 2026 | Capa de IA | Extractor de pedidos (JSON validado), ERP simulado, modelo semántico, motor de opciones, respuestas ES / 中文, memoria de contexto |
| 4 | 23 – 27 nov 2026 | Capa de IA | Harness de punta a punta, LLM simulado, banco de pruebas, API y manual |
| 5 | 1 – 3 dic 2026 | Ambos | Documentación del repositorio |

## Cómo probarlo

```bash
# Chatbot de preguntas frecuentes
cd chatbot-faq
pip install -r requirements.txt
python simulador.py        # chatear con el bot en la consola
python -m pytest -q        # 46 pruebas

# Capa de IA (sin servidor ni GPU, con LLM simulado)
cd ../capa-ia
pip install -r requirements.txt
python harness.py          # un pedido en chino y uno en castellano
python banco_pruebas.py    # precisión y tiempo por mensaje
```

Cada carpeta tiene su `LEEME.md` con el detalle de instalación y operación.

## Stack

Python 3.12 · FastAPI · Pydantic · SQLite · PostgreSQL + pgvector (propuesto) · Ollama / vLLM con Qwen · WhatsApp Cloud API · Docker
