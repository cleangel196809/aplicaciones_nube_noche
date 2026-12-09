# ADR-010 · Imagen multietapa sobre python:3.13-slim con usuario 10001

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)

## Contexto

Cada servicio debe ser una imagen reproducible de menos de 250 MB, sin secretos en sus capas, que no corra como root y que reciba el `SIGTERM` para apagarse con elegancia. La imagen del Parcial 1 era de una sola etapa, copiaba `uv` a la imagen final y corría como root.

## Alternativas consideradas

1. **Una sola etapa** (`FROM python:3.13-slim` + `uv sync`).
   - En contra: la herramienta de construcción queda en la imagen final; más peso y superficie de ataque.
2. **Alpine** (`python:3.13-alpine`).
   - A favor: base pequeña.
   - En contra: musl en lugar de glibc; varias ruedas (`psycopg[binary]`, `cryptography`) no tienen versión precompilada y hay que compilar, lo que hace la construcción lenta y frágil.
3. **Distroless** (`gcr.io/distroless/python3`).
   - A favor: sin shell ni gestor de paquetes.
   - En contra: la versión de Python la fija la imagen base, no el proyecto; depurar en kind sin shell es más difícil para el equipo.
4. **Multietapa**: construcción con la imagen de `uv`, ejecución en `python:3.13-slim` con usuario propio.

## Decisión

Alternativa 4, con la plantilla del kit:

- Etapa `build`: `COPY pyproject.toml uv.lock` → `uv sync --frozen --no-dev --no-install-project` → `COPY app` → `uv sync --frozen --no-dev`. Las dependencias quedan en una capa que solo se invalida si cambia el lock.
- Etapa `runtime`: `python:3.13-slim`, usuario `andino` con **UID 10001**, `USER 10001`, `HEALTHCHECK` sobre `/health/live`, `CMD` en **forma exec**.
- `.dockerignore` excluye `.venv`, `.git`, `tests`, `.env*` y cachés. Etiqueta de versión fija (`1.0.0`) en local y **SHA del commit** desde CI; nunca `latest`.
- En Kubernetes se refuerza: `runAsNonRoot`, `readOnlyRootFilesystem`, `capabilities: drop [ALL]`, `allowPrivilegeEscalation: false`.

## Consecuencias

**Positivas**
- La imagen final no tiene `uv`, ni compiladores, ni pruebas, ni secretos.
- Un cambio de código reconstruye en segundos (la capa de dependencias se reutiliza).

**Negativas**
- `python:3.13-slim` trae paquetes Debian con CVE sin parche publicado; trivy se configura con `ignore-unfixed` y la deuda queda registrada en la lista de producción.

## Evidencia en el repositorio

- `servicios/ms-pagos/Dockerfile`, `.dockerignore`.
- CI: «Tamaño < 250 MB y usuario 10001» y «trivy» en `.github/workflows/ms-pagos.yml`; `evidencias/01-imagen.txt` (`docker image ls`, `id -u`, `docker history`).
