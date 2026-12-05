# ADR-0003 · Imagen multietapa sobre Alpine, uid 10001, para ms-confiabilidad

- **Estado:** aceptada · **Fecha:** 2026-12-03 · **Autor:** Carlos Andrés Wilches Guerra (A06)
- **Relacionadas:** ADR-0009 (secretos fuera de la imagen), ADR-0017 (keep-alive de uvicorn)

## Contexto

El Parcial 3 pide que la imagen `mercadoandino/ms-confiabilidad:1.0.0` pese menos de 250 MB, corra
con uid 10001 (nunca root), use la forma exec de `CMD`, tenga `HEALTHCHECK` y no lleve secretos en
ninguna capa. La primera versión, sobre `python:3.13-slim` (Debian), pesaba **329 MB**: la base trae
mucho sistema operativo que el servicio no usa.

## Decisión

Elegí **dos etapas sobre Alpine** (`ghcr.io/astral-sh/uv:0.13.7-python3.13-alpine` para construir y
`python:3.13-alpine3.23` para ejecutar) frente a Debian slim, porque el requisito era bajar de 250 MB
sin perder herramientas de diagnóstico. En la primera etapa `uv sync --frozen --no-dev` arma el
entorno; a la segunda solo pasan `.venv` y `app/`. El manifiesto y el candado se copian antes que el
código para que la capa de dependencias se reutilice.

**Enmienda del 2026-12-05 (trivy).** El escaneo de la tubería encontró 12 CVE altas con arreglo:
7 en paquetes de Alpine de la base (busybox, openssl) y 5 en lo que pip trae por dentro (urllib3,
msgpack, setuptools). La base publicada todavía no las corregía, así que la etapa de ejecución
quedó en dos pasos: `base` hace `apk upgrade` y desinstala pip (el entorno ya viene armado y en
ejecución nadie debe instalar nada), y `runtime` parte de `scratch` y copia ese sistema ya parchado
con `COPY --from=base / /`. Con el `apk upgrade` en una capa encima de la base, la imagen pasaba de
223 a 240 MB porque los paquetes viejos seguían en la capa de abajo (las capas solo suman);
aplanada en una capa queda en 215 MB.

## Consecuencias

- **Resultado:** 215,5 MB (`docker image inspect`: 215 528 116 bytes en el ensayo desde cero del 5
  de diciembre; `docker image ls` lo redondea a 216MB), `id -u` = 10001, trivy sin CVE críticas ni
  altas con arreglo, `docker history` de 8 capas sin secretos (verificación 3 de
  `scripts/e2e-k8s.sh`; [imagen.txt](../evidencias/ms-confiabilidad/p3/imagen.txt)).
- Al partir de `scratch` no se hereda el `ENV` de la imagen de Python: `PATH` y `LANG` se declaran en
  el Dockerfile. **Costo:** el `apk upgrade` depende del día en que se construye. **Mitigación:** la
  tubería escanea cada imagen antes de publicarla y corre cada noche, así que una CVE nueva se ve al
  otro día.
- **Costo:** Alpine usa musl en vez de glibc; una dependencia sin rueda `musllinux` obligaría a
  compilar (y a meter un compilador en la etapa 1). **Mitigación:** todas las dependencias actuales
  publican ruedas musllinux (psycopg[binary], cryptography, pydantic-core) y `uv.lock` fija versiones.
- El `HEALTHCHECK` usa Python (`urllib`) y no `curl`: no hay que instalar nada más.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| `python:3.13-slim` (Debian) en una etapa | 329 MB: no cumple el límite |
| Distroless de Python | Trae su propio Python (no 3.13 exacto) y no tiene `sh` para depurar en clase |
| Compilar todo en la imagen final | Deja compiladores y caché de `uv` en una capa: más peso y más superficie de ataque |
