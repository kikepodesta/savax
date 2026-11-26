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
├── docker-compose.yml          postgres, redis, web, celery, voice_worker, caddy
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
└── voice_worker/               Servicio FastAPI + Pipecat en tiempo real

--------------------------------------------------------------------------------
3. ARRANQUE RÁPIDO EN LOCAL (DOCKER)
--------------------------------------------------------------------------------
1. Copiar variables de entorno:
   cp .env.example .env

2. Construir y levantar los servicios:
   docker compose up --build -d

3. Ejecutar migraciones de base de datos:
   docker compose exec web python manage.py migrate

4. Ejecutar la suite de tests:
   docker compose exec web pytest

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