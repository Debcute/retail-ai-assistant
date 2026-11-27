# Harness del Módulo IA · capa de IA para supermercados mayoristas

El harness es el código que rodea al modelo de lenguaje y hace que el Módulo IA funcione de punta a punta. El LLM solo interpreta el mensaje. Todo lo demás lo hace el harness: armar el contexto, validar, buscar en el catálogo, convertir unidad / bulto / pallet, consultar el ERP, armar las opciones, responder en el idioma del comprador, confirmar el pedido y aprender.

```
mensaje (portal B2B)
  → registro del evento
  → contexto: reglas + perfil del comprador + glosario + ejemplos + conversación
  → LLM: pedido estructurado (JSON validado, con 1 reintento si falla)
  → modelo semántico: sinónimos ES / 中文, búsqueda en catálogo, conversión unidad · bulto · pallet
  → ERP: precio y stock reales
  → motor de opciones: hasta 3 por producto (historial, preferencias, stock)
  → control "regla de oro": ningún precio ni SKU sale de otro lado que no sea el ERP
  → respuesta en castellano o chino (plantillas, sin precios inventados)
  → confirmación ("1A, 2B") → alta del pedido en el ERP → aprendizaje de preferencias
```

## Archivos

| Archivo | Qué hace |
|---|---|
| `harness.py` | Orquestador: `procesar()` y `confirmar()` |
| `api.py` | API para el portal B2B: `/v1/mensaje`, `/v1/confirmar`, `/v1/salud` (con token) |
| `extractor_pedidos.py` | Prompt, ejemplos y esquema del pedido (incluye unidad, bulto y pallet) |
| `memoria_contexto.py` | Componentes de contexto y reglas de aprendizaje |
| `modelo_semantico.py` | Sinónimos, búsqueda en catálogo y conversión de unidades |
| `motor_opciones.py` | Ranking de opciones con historial, preferencias y stock |
| `respuestas.py` | Mensajes al comprador en ES / 中文 |
| `erp_mock.py` | ERP simulado con datos de prueba (13 SKUs, 2 compradores) |
| `llm_simulado.py` | LLM simulado para probar sin servidor |
| `banco_pruebas.py` | Banco de pruebas: precisión y tiempo por mensaje |

## Cómo correrlo

```bash
pip install pydantic requests fastapi uvicorn
python harness.py                       # demo: un pedido en chino y uno en castellano
python banco_pruebas.py                 # banco de pruebas con LLM simulado
HARNESS_LLM=ollama LLM_MODEL=qwen3.5:9b python banco_pruebas.py   # con el modelo real
uvicorn api:app --port 8080             # API para el portal B2B
```

Cada evento queda en `registro_eventos.jsonl`: mensaje, interpretación, opciones, tiempos y confirmación. Es el registro de conversaciones de la arquitectura.

## Qué se reemplaza para producción

| Hoy (simulado) | En el servidor | Quién |
|---|---|---|
| `llm_simulado` | Ollama / vLLM con Qwen (`HARNESS_LLM=ollama`) | Equipo IA |
| `ErpMock` | Conector real con los accesos 1 a 6 (mismos métodos) | Integrador + Equipo IA |
| Búsqueda por texto (difflib) | Embeddings + pgvector | Equipo IA |
| Perfiles y sesiones en memoria | PostgreSQL (esquema en `memoria_contexto.py`) | Equipo IA |
| Token fijo | Token del integrador + HTTPS detrás de Nginx/Caddy | Integrador |

## Pendiente de definir con el cliente

- Si "caja" y "pack" equivalen siempre a un bulto cerrado. Hoy se tratan igual.
- Cuándo un reemplazo rechazado pasa a ser regla del comprador. Hoy se registra y queda para aprobación.
- Los 50 a 100 pedidos reales para el banco de pruebas.
