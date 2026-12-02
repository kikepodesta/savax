================================================================================
SAVAX — Your business. Always on.
================================================================================

SAVAX es una plataforma inteligente impulsada por IA que actúa como secretaria
virtual 24/7 y sistema integral de gestión, agenda y protección de cobros
(SAVAX Secure) para profesionales independientes y pequeños negocios.

Verticales soportadas:
  - WELLNESS     (masajistas, reflexólogos, acupuntores, terapeutas holísticos)
  - SPIRITUAL    (tarotistas, astrólogos, videntes, servicios espirituales)
  - BEAUTY       (centros de estética, peluquerías, cuidado personal)
  - PROFESSIONAL (consultores, asesores, abogados)

--------------------------------------------------------------------------------
1. STACK TECNOLÓGICO
--------------------------------------------------------------------------------
- Backend Core:   Python 3.12+, Django 5.x (Uvicorn ASGI), Django Ninja
- Base de Datos:  PostgreSQL 16 (psycopg v3)
- Autenticación:  CustomUser (login por email) + JWT (django-ninja-jwt)
- Tareas Async:   Celery + Redis (recordatorios, WhatsApp/SMS, limpieza HOLDs)
- Voz IA 24/7:    FastAPI + Pipecat (Twilio Media Streams, Silero VAD local,
                  Deepgram Nova-3 STT, OpenAI LLM, Cartesia Sonic TTS)
- Pagos:          Stripe Connect Express (SAVAX Secure / Auth & Capture /
                  Tap to Pay) + soporte modular PaymentProvider
- Despliegue:     Docker Compose + Caddy (SSL automático)
                  Paridad exacta entre entorno local y VPS Linux (IONOS)

--------------------------------------------------------------------------------
2. ESTRUCTURA DEL REPOSITORIO (MONOREPO)
--------------------------------------------------------------------------------
savax-backend/
├── AGENTS.md                   Reglas de arquitectura y Data Model canónico
├── README.txt                  Este archivo
├── docker-compose.yml          postgres, redis, web, celery_worker, celery_beat, caddy (voice_worker en fase 2)
├── .env.example                Plantilla de variables de entorno
├── requirements.txt            Dependencias Python
├── docs/
│   ├── PRODUCT_OVERVIEW.md     Visión, verticales y matriz de planes
│   └── specs/
│       ├── 01_booking_engine.md    Motor de horarios, HOLD 15 min y Waitlist
│       ├── 02_payments_secure.md   Stripe Connect, SAVAX Secure y bonos
│       └── 03_ai_assistants.md     Worker de voz Pipecat y asistente WhatsApp
├── core/                       Configuración Django, ASGI/WSGI y CustomUser
├── booking/                    App principal (models, services, api, tasks)
├── templates/                Widget público y panel del profesional (Django templates)
├── tests/                    pytest (concurrencia, HOLD, waitlist, webhooks, pago tardío)
└── voice_worker/             (fase 2) Servicio FastAPI + Pipecat en tiempo real

--------------------------------------------------------------------------------
3. ARRANQUE RÁPIDO EN LOCAL (DOCKER)
--------------------------------------------------------------------------------
1. Copiar variables de entorno y generar la clave Fernet (FIELD_ENCRYPTION_KEY):
   cp .env.example .env
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

2. Construir y levantar los servicios (postgres, redis, web, celery_worker,
   celery_beat; las migraciones se aplican al arrancar `web`):
   docker compose up --build -d
   (producción con Caddy + SSL: SAVAX_DOMAIN=midominio.es docker compose --profile prod up -d)

3. Datos de demo (negocio /demo/ y login demo@savax.app / demo1234):
   docker compose exec web python manage.py seed_demo

4. Abrir:
   - Widget público:  http://localhost:8000/demo/
   - Gestión del profesional: http://localhost:8000/gestion/ (`/panel/` redirige)
   - API (OpenAPI):   http://localhost:8000/api/docs

5. Tests (requieren PostgreSQL; build con dependencias de desarrollo):
   INSTALL_DEV=true docker compose build && docker compose run --rm web pytest
   o en local: pip install -r requirements-dev.txt && pytest

Sin claves de Stripe y con DJANGO_DEBUG=1 se usa un gateway simulado: el
onboarding de Stripe Connect y el checkout se pueden probar de punta a punta.

--------------------------------------------------------------------------------
4. DOCUMENTACIÓN Y DESARROLLO
--------------------------------------------------------------------------------
- Antes de implementar cualquier módulo o PR, consultar AGENTS.md y la
  especificación correspondiente dentro de docs/specs/.
- Toda la lógica transaccional (disponibilidad, bloqueos HOLD, pagos) vive
  exclusivamente en booking/services/ como única fuente de la verdad.

--------------------------------------------------------------------------------
PROPIEDAD Y CONFIDENCIALIDAD
--------------------------------------------------------------------------------
Código propietario y confidencial — SAVAX. Todos los derechos reservados.
## Idiomas y países

- Países soportados: España (EUR), México (MXN) y Argentina (ARS), configurados en `core/countries.py` (moneda, zonas horarias, prefijo telefónico, idioma, textos legales y proveedores de pago). `Company.country` se elige al registrarse.
- Idiomas: `es` (base), `es-mx`, `es-ar` y `en`. El visitante puede elegir idioma (cookie); si no, el widget usa el idioma del país del negocio.
- Tras cambiar textos: `python manage.py makemessages -l en -l es_MX -l es_AR --ignore=.venv --ignore=tests`, traducir `locale/*/LC_MESSAGES/django.po` y `python manage.py compilemessages` (los `.mo` se versionan).

## Marca de la empresa y vuelta a su web

- **Mi empresa → Imagen de marca:** logo (PNG/JPG/WebP, 2 MB) y colores principal/secundario. Se aplican a la página pública de reservas y a los códigos del botón (el color del texto se elige solo para que contraste).
- **Volver a tu web:** tras reservar, el cliente ve "Volver a <negocio>". Destino: el `?return=` con el que llegó (solo URLs del dominio de `website`/`return_url` de la empresa, para evitar redirecciones abiertas) o, si no, `return_url`/`website`. El botón flotante (URL estable `/widget.js`, que redirige al estático con hash) envía la página actual como `return` y abre en la misma pestaña (`data-new-tab="true"` / `data-return="false"` para cambiarlo).
- Los logos se guardan en `MEDIA_ROOT` (volumen `media` en docker-compose) y Django los sirve en `/media/` mientras `SERVE_MEDIA=1`.

## Términos y condiciones y consentimientos

- Admin → **Legal documents**: T&C y política de privacidad de SAVAX, versionados por país e idioma (sin país = por defecto), con fecha de vigencia y huella SHA-256. Un documento ya aceptado no se puede editar ni borrar: se publica una versión nueva (acción "Duplicar como nueva versión").
- El checkbox del checkout enlaza (en otra pestaña) al documento exacto vigente (`/legal/d/<id>/`; `/legal/terms/` y `/legal/privacy/` muestran el vigente por país). El formulario fija id + huella: si cambian mientras el cliente reserva, se desmarca la casilla y se pide aceptar otra vez. Las citas creadas sin el formulario (lista de espera, cobro de reservas manuales) piden la aceptación al confirmar o pagar.
- Un documento publicado (activo y vigente) o aceptado no se puede modificar: ni desde el admin ni por código. El HTML se sanea (nh3).
- API: `GET /api/public/<slug>/legal-documents` devuelve los documentos vigentes; `POST .../bookings` registra aceptación solo de los ids enviados en `accepted_documents`.
- Cada reserva guarda un `ConsentRecord` por documento: versión, huella, texto exacto del checkbox, fecha y hora, IP, navegador, idioma, país y canal. Se ve en el detalle de la cita y en el admin (solo lectura).
- Los textos iniciales (`core/legal_seed`) son borradores genéricos: revisarlos con legal antes de producción.

## Cuenta, recuperación de contraseña y plantillas de mensajes

- Gestión → **Mi empresa** (`/gestion/empresa/`): datos públicos del negocio (descripción, contacto, web, Instagram) y reglas de reserva. **Mi cuenta** (`/gestion/cuenta/`): datos del usuario y cambio de contraseña.
- Login con "¿Olvidaste tu contraseña?" (`/gestion/password/reset/`): enlace de un solo uso válido `PASSWORD_RESET_TIMEOUT` segundos, limitado a 5 solicitudes/hora por IP y por email, sin revelar si la cuenta existe. Cada cambio de contraseña envía un aviso de seguridad.
- Los emails se envían desde Celery (la respuesta de "recuperar contraseña" no depende del SMTP). Las plantillas editables solo admiten etiquetas de control (`if`/`for`, sin filtros) y el HTML resultante se sanea: se eliminan scripts y cualquier enlace, imagen o `url()` fuera de `SITE_URL` y `EMAIL_LINK_HOSTS`. El backend de consola solo se permite con `DJANGO_DEBUG=1`.
- Cambiar el email de acceso pide la contraseña actual y avisa a la dirección anterior.
- `NUM_PROXIES` (1 detrás de Caddy) controla si se confía en `X-Forwarded-For` para la IP de consentimientos, waivers y límites.
- Email por variables de entorno (`EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`/`EMAIL_USE_SSL`, `DEFAULT_FROM_EMAIL`, `SUPPORT_EMAIL`). Ver `.env.example`.
- Plantillas en el admin (**Message templates**): por mensaje (`PASSWORD_RESET`, `PASSWORD_CHANGED`, `WELCOME`), canal (`EMAIL`, `WHATSAPP`), país e idioma. Resolución: país+idioma → país → idioma → por defecto; si se borra la de por defecto se usa la incorporada en `booking/services/message_defaults.py`. Sintaxis de plantillas Django, con vista previa en el admin. El HTML se envuelve en `templates/emails/layout.html`.
