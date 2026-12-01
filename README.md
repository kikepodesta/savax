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
