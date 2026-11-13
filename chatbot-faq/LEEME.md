# SuperMayorista · Chatbot de preguntas frecuentes (WhatsApp)

Responde solo las preguntas frecuentes de clientes minoristas que definió el área de Atención al Cliente: sucursal, horarios, feriados, medios de cobro y ofertas. Si no entiende la consulta, envía el mensaje automático acordado con el negocio y deja la conversación para una persona.

No usa LLM: reconoce palabras clave y responde con textos fijos. Por eso es rápido, no inventa datos y puede funcionar desde el primer día. Más adelante se puede conectar al Módulo IA (Qwen) para las consultas que hoy no entiende.

## Cómo funciona

```
Cliente escribe por WhatsApp
  → Meta envía el mensaje al webhook (POST /webhook/whatsapp)
  → se valida la firma de Meta y se descartan mensajes repetidos
  → ¿una persona está atendiendo a ese cliente?  sí → el bot no responde
  → motor_faq: detecta el tema (sucursales, horarios, feriados, pagos, ofertas, persona)
  → responde con el texto de faq.yaml (nunca envía un dato marcado [a confirmar])
  → registra todo en conversaciones.db y marca "pendiente" si tiene que responder una persona
```

## Archivos

| Archivo | Qué hace |
|---|---|
| `faq.yaml` | **Las respuestas.** Es el único archivo que hay que editar para cambiar lo que dice el bot |
| `motor_faq.py` | Detecta el tema de la consulta y arma la respuesta |
| `bot.py` | Une el motor con el registro: duplicados, pausa con humano, no repetir el mensaje automático |
| `conversaciones.py` | Registro en SQLite: mensajes, pendientes, pausas |
| `canal_whatsapp.py` | Webhook y envío por WhatsApp Cloud API |
| `canal_telegram.py` | Canal Telegram opcional (para probar sin esperar a Meta) |
| `app.py` | Servicio web (FastAPI) con todas las rutas |
| `simulador.py` | Probar el bot desde la consola, sin WhatsApp |
| `tests/test_bot.py` | 46 pruebas automáticas |
| `Dockerfile`, `docker-compose.yml`, `.env.example` | Instalación en el servidor |

## Reglas del bot

| Situación | Qué hace |
|---|---|
| Pregunta reconocida con datos confirmados | Responde con el texto de `faq.yaml` |
| Pregunta reconocida con datos incompletos | Envía lo confirmado; si falta todo, avisa que responde una persona. Queda **pendiente** |
| Varias preguntas en un mensaje | Responde cada tema |
| Saludo solo / "gracias" | Menú de bienvenida / respuesta corta. En WhatsApp el menú sale como mensaje de lista (botón "Ver opciones" con las 6 opciones); si Meta la rechaza, sale en texto numerado |
| El cliente elige una opción de la lista o escribe un número del 1 al 6 | Responde la opción del menú |
| No entiende (o audio, foto, etc.) | Envía el mensaje automático acordado con la información útil confirmada. Queda **pendiente** |
| Sigue sin entender en la misma sesión | Envía "Recibimos tu mensaje…" para no repetir el mensaje largo |
| Pide hablar con una persona | Avisa la derivación y **se pausa 4 h** con ese cliente |
| Alguien del equipo responde a mano desde la app | **Se pausa 4 h** con ese cliente (eco de coexistencia) |
| Meta reenvía el mismo mensaje | Lo ignora (no contesta dos veces) |

## Antes de salir a producción: datos que faltan

Completar en `faq.yaml` reemplazando cada `[a confirmar]`:

| Dato | Estado |
|---|---|
| Sucursal Centro | Completo (la sucursal Norte no se informa) |
| Lunes a Sábado 07:00 a 18:00 | Completo |
| Domingos | Completo |
| Feriados | Completo |
| Medios de cobro | Completo |
| Ofertas (canal de WhatsApp) | Completo |
| Mínimo de compra en salón | Se sacó del bot (1 dic 2026) |

Mientras falten, el bot **no** los envía: deriva a una persona. `GET /v1/salud` muestra qué falta.

## Probarlo en una computadora

```bash
pip install -r requirements.txt
python simulador.py          # chatear con el bot en la consola
python -m pytest -q          # pruebas automáticas
```

## Instalación en el servidor

1. Copiar la carpeta al servidor y crear el `.env` desde `.env.example`.
2. `docker compose up -d --build`
3. Publicar el servicio con HTTPS. Meta solo envía a una dirección HTTPS pública. Opciones:
   - **Cloudflare Tunnel** (sin abrir puertos): `cloudflared tunnel --url http://localhost:8090` o un túnel con nombre apuntando a `bot.example.com`.
   - Nginx o Caddy con certificado, apuntando a `localhost:8090`.
4. Verificar: `https://<dominio>/v1/salud` debe responder `"ok": true`.

## Conectar WhatsApp (Meta)

Lo hace quien administre la cuenta de Meta de SuperMayorista, con acceso al celular de Atención al Cliente.

1. **Cuenta comercial de Meta** de SuperMayorista (business.facebook.com), verificada si es posible.
2. En **developers.facebook.com** crear una app de tipo *Business* y agregar el producto **WhatsApp**.
3. **Conectar el número actual en coexistencia** ("conectar un número de la app WhatsApp Business"). Así el número sigue funcionando en el celular y el equipo puede seguir respondiendo a mano. Requisitos: app WhatsApp Business actualizada y el número sin otro proveedor de API conectado. Si la opción no aparece en el registro directo, se hace con un proveedor (BSP) que la ofrezca.
4. **Webhook**: URL `https://<dominio>/webhook/whatsapp`, token de verificación = `WA_VERIFY_TOKEN`. Suscribir los campos `messages` y `smb_message_echoes`.
5. **Token permanente**: crear un *System User* en la cuenta comercial, darle permiso sobre la app y la cuenta de WhatsApp, generar el token con `whatsapp_business_messaging` y `whatsapp_business_management` → `WA_TOKEN`.
6. Copiar el **Phone number ID** → `WA_PHONE_NUMBER_ID` y el **App Secret** → `WA_APP_SECRET`.
7. Aplicar los cambios del `.env`: `docker compose up -d` (`docker compose restart` **no** vuelve a leer el `.env`). Escribir al número desde otro celular.

**Ojo con Argentina:** si los envíos fallan con "número no permitido" o "recipient not in allowed list" (frecuente en modo prueba), poner `WA_AR_QUITAR_9=1`.

**Costos:** responder dentro de las 24 h desde el último mensaje del cliente es una conversación de servicio. El bot nunca escribe primero, así que no usa plantillas pagas. Confirmar las tarifas vigentes de Meta para Argentina antes del lanzamiento.

## Operación diaria

| Tarea | Cómo |
|---|---|
| Cambiar una respuesta | Editar `faq.yaml` y llamar `POST /v1/recargar` (o reiniciar). Si el YAML tiene un error, se mantiene la versión anterior |
| Ver quién espera respuesta humana | `GET /v1/pendientes` |
| Devolverle el bot a un cliente | `POST /v1/reactivar` con `{"canal":"whatsapp","cliente":"549..."}` (si no, se reactiva solo a las 4 h) |
| Ver cuántas consultas resolvió | `GET /v1/resumen` |
| Agregar palabras que no reconoce | Sumarlas en `palabras_clave` de `faq.yaml` |

Todas las rutas `/v1/*` (salvo `salud`) piden `Authorization: Bearer <API_TOKEN>`.

```bash
curl -H "Authorization: Bearer $API_TOKEN" https://<dominio>/v1/pendientes
```

## Integración con el portal B2B

`POST /v1/faq` con `{"cliente": "<id comprador>", "texto": "...", "canal": "portal"}` devuelve `{"mensajes": [...]}`. El integrador lo puede llamar desde la pantalla de chat del portal B2B antes de pasar el mensaje al Módulo IA.

## Privacidad

`conversaciones.db` guarda teléfonos y mensajes de clientes. Debe quedar solo en el servidor, con respaldo, y no se comparte. Definir con el negocio cuánto tiempo se conserva.
