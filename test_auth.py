#!/usr/bin/env python3
"""Tests for the API-key middleware, calling the ASGI app directly (no network, no httpx, no server).

Runs against a throwaway SQLite file with the calendar sync off.
Usage: python test_auth.py
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Configure before importing the app: main.py reads the environment at import time.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="homeapi_authtest_"), "test.db")
os.environ["GOOGLE_CALENDAR_ENABLED"] = "0"
os.environ["API_KEY"] = "test-key-123"
os.environ.pop("DISABLE_API_KEY_AUTH", None)

from app.main import app  # noqa: E402


def call(method, path, headers=None):
    """One request straight into the ASGI app. Returns (status, response headers, parsed body or None)."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 1234),
    }
    out = {"status": None, "headers": {}, "body": b""}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = {k.decode().lower(): v.decode() for k, v in message["headers"]}
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")

    asyncio.run(app(scope, receive, send))
    try:
        body = json.loads(out["body"]) if out["body"] else None
    except ValueError:
        body = None
    return out["status"], out["headers"], body


def check(name, condition):
    print(f"  [{'OK' if condition else 'FAIL'}] {name}")
    return condition


def main():
    results = []
    good = {"X-API-Key": "test-key-123"}

    print("Rutas protegidas")
    for path in ("/categories/", "/meals/", "/daily-menu/", "/ingredients/", "/calendar/status"):
        status, _, _ = call("GET", path)
        results.append(check(f"GET {path} sin clave -> 401 (fue {status})", status == 401))
    status, _, body = call("GET", "/meals/", {"X-API-Key": "otra"})
    results.append(check(f"clave incorrecta -> 401 (fue {status})", status == 401))
    results.append(check("el 401 es JSON con `detail`", isinstance(body, dict) and "detail" in body))
    status, _, _ = call("GET", "/meals/", {"X-API-Key": "test-key-123 "})
    results.append(check(f"clave con espacio extra -> 401 (fue {status})", status == 401))
    status, _, _ = call("GET", "/meals/", {"X-API-Key": "test-key-12"})
    results.append(check(f"prefijo de la clave -> 401 (fue {status})", status == 401))
    status, _, _ = call("POST", "/categories/", {})
    results.append(check(f"POST sin clave -> 401 (fue {status})", status == 401))
    status, _, _ = call("DELETE", "/meals/1", {})
    results.append(check(f"DELETE sin clave -> 401 (fue {status})", status == 401))

    print("Clave correcta")
    status, _, _ = call("GET", "/categories/", good)
    results.append(check(f"GET /categories/ con clave -> 200 (fue {status})", status == 200))
    status, _, _ = call("GET", "/meals/", good)
    results.append(check(f"GET /meals/ con clave -> 200 (fue {status})", status == 200))

    print("Rutas públicas")
    for path in ("/", "/docs", "/openapi.json"):
        status, _, _ = call("GET", path)
        results.append(check(f"GET {path} sin clave -> 200 (fue {status})", status == 200))

    print("CORS")
    status, headers, _ = call(
        "OPTIONS",
        "/meals/",
        {"Origin": "https://example.org", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-api-key"},
    )
    results.append(check(f"preflight sin clave -> 200 (fue {status})", status == 200))
    status, headers, _ = call("GET", "/meals/", {"Origin": "https://example.org"})
    results.append(check("el 401 también lleva cabeceras CORS", status == 401 and "access-control-allow-origin" in headers))

    print("Arranque")
    probe = (
        "import os,sys; sys.path.insert(0, %r); os.environ.pop('API_KEY', None); "
        "os.environ.pop('DISABLE_API_KEY_AUTH', None); os.environ['DB_PATH'] = %r; import app.main"
    ) % (HERE, os.environ["DB_PATH"])
    run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    results.append(check("sin API_KEY la API no arranca", run.returncode != 0 and "API_KEY is not set" in run.stderr))

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
