# Imagen de ms-confiabilidad (A06, Parcial 3).
# Dos etapas: en la primera uv arma el entorno con las dependencias; a la segunda solo pasan
# el entorno ya armado y el código. Compiladores, caché de uv y archivos de construcción se
# quedan en la primera etapa y NO llegan a la imagen final.

# ---------- Etapa 1: construir el entorno (se descarta al terminar) ----------
# Versión fija de uv y de Python (nunca "latest": la misma imagen hoy y dentro de un mes).
# Alpine y no Debian slim: con slim la imagen pesaba 329 MB (límite 250) porque la base trae
# mucho más sistema operativo. Todas las dependencias publican ruedas musllinux. ADR-0003
FROM ghcr.io/astral-sh/uv:0.13.7-python3.13-alpine AS build
# Bytecode precompilado (arranca más rápido), copiar en vez de enlazar, y nunca descargar otro Python
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Primero SOLO el manifiesto y el candado: esta capa se reutiliza mientras no cambien las dependencias
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
# El código cambia casi a diario: va DESPUÉS para no invalidar la capa de dependencias
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---------- Etapa 2: la base parchada (se aplana en la etapa 3) ----------
# Mismo Python y mismo Alpine que la etapa 1 (el entorno virtual apunta a /usr/local/bin/python3)
FROM python:3.13-alpine3.23 AS base
# Parches y fuera pip: trivy encontró 12 CVE altas con arreglo, 7 en paquetes de Alpine (busybox,
# openssl) y 5 en lo que pip trae por dentro (urllib3, msgpack, setuptools). La base publicada aún
# no trae los parches: apk upgrade los trae, y pip sobra porque el entorno ya viene armado.
# Usuario propio sin privilegios: uid y gid 10001, sin carpeta personal ni shell. Nunca root.
RUN apk upgrade --no-cache \
 && python -m pip uninstall -y -q pip \
 && rm -rf /usr/local/lib/python3.13/ensurepip \
 && addgroup -g 10001 -S andino \
 && adduser -u 10001 -G andino -S -D -H -s /sbin/nologin andino

# ---------- Etapa 3: lo mínimo para ejecutar ----------
# Las capas se suman: con el apk upgrade en una capa encima de la base, los paquetes viejos seguían
# en la capa de abajo y la imagen pasaba de 223 a 240 MB. Copiar el sistema ya parchado sobre
# scratch lo deja en UNA capa sin duplicados. Como no se hereda el ENV de la base, PATH y LANG van aquí.
FROM scratch AS runtime
COPY --from=base / /
WORKDIR /app
COPY --from=build --chown=andino:andino /app /app
# Sin secretos aquí: las credenciales llegan en tiempo de ejecución (Secret de Kubernetes o env_file)
ENV PATH="/app/.venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin" LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8005
# Docker revisa la vitalidad (no la base): si el proceso deja de responder, se marca "unhealthy"
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8005/health/live', timeout=2)"]
# Forma exec: uvicorn es el PID 1 y recibe SIGTERM directo (termina lo que está atendiendo y sale).
# --timeout-keep-alive 65: más que los 30 s con que Traefik cierra sus conexiones ociosas. Con el valor
# por defecto (5 s) uvicorn cerraba una conexión justo cuando Traefik la reusaba: la carga de Locust
# lo mostró como un 502 suelto en 18 361 peticiones. Cierra primero el cliente, nunca el servidor. ADR-0017
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8005", "--timeout-keep-alive", "65"]
