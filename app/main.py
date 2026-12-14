from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
import os
import secrets

from . import calendar_sync
from .db import init_database
from .routers import categories, meals, daily_menu, ingredients, bring, calendar

# Inicializar base de datos
init_database()

app = FastAPI(
    title="Home API - Gestor de Menú Semanal",
    description="API para gestionar comidas, cenas y menú semanal",
    version="1.0.0"
)

# API Key para autenticación. No hay valor por defecto: una clave conocida (estaba publicada en el README)
# equivale a no tener clave. Sin API_KEY la API no arranca, salvo con DISABLE_API_KEY_AUTH (solo desarrollo local).
API_KEY = os.getenv("API_KEY", "")
DISABLE_API_KEY_AUTH = os.getenv("DISABLE_API_KEY_AUTH", "0").lower() in {"1", "true", "yes"}

if not DISABLE_API_KEY_AUTH and not API_KEY:
    raise RuntimeError(
        "API_KEY is not set. Define it in the environment (docker compose reads it from .env), "
        "or set DISABLE_API_KEY_AUTH=1 for local development only."
    )

# Rutas que no piden clave. Comparación exacta: con `startswith("/")` todas las rutas eran públicas.
PUBLIC_PATHS = frozenset({"/", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})

# Orígenes que pueden llamar a la API desde un navegador, separados por comas. "*" por defecto porque la clave
# viaja en una cabecera (no hay cookies), así que un origen ajeno sin la clave no consigue nada.
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]


def api_key_matches(candidate: str | None) -> bool:
    """Comparación en tiempo constante; en bytes porque compare_digest rechaza str no ASCII."""
    if not candidate:
        return False
    return secrets.compare_digest(candidate.encode("utf-8"), API_KEY.encode("utf-8"))


# Middleware de autenticación por API Key
class AuthenticationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if DISABLE_API_KEY_AUTH:
            return await call_next(request)

        # El preflight de CORS no lleva la clave
        if request.method == "OPTIONS" or request.url.path in PUBLIC_PATHS:
            return await call_next(request)

        if not api_key_matches(request.headers.get("X-API-Key")):
            # JSONResponse, no HTTPException: desde un BaseHTTPMiddleware esa excepción acaba en un 500.
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": "API Key invalida o no proporcionada"},
                headers={"WWW-Authenticate": "X-API-Key"},
            )

        return await call_next(request)


# Configurar middleware (el último añadido es el más externo: CORS responde también a los 401)
app.add_middleware(AuthenticationMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registrar routers
app.include_router(categories.router)
app.include_router(meals.router)
app.include_router(ingredients.router)
app.include_router(bring.router)
app.include_router(daily_menu.router)
app.include_router(calendar.router)


@app.on_event("startup")
def iniciar_sincronizacion_calendario():
    """Arranca el worker que publica el menú en Google Calendar (si está activo)"""
    calendar_sync.start_worker()


@app.on_event("shutdown")
def detener_sincronizacion_calendario():
    calendar_sync.stop_worker()


@app.get("/", tags=["root"])
def root():
    """Endpoint raíz de la API"""
    return {
        "mensaje": "Bienvenido a Home API - Gestor de Menú Semanal",
        "documentacion": "/docs",
        "version": "1.0.0"
    }
