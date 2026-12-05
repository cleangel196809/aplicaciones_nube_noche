# ADR-0018 · Locust corre en un contenedor dentro de la red de kind

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0002 (kind), ADR-0015 (muestreo)

## Contexto

El p95 de Locust se compara con el SLO (300 ms) y decide la verificación 12. En Windows, Docker
Desktop reenvía `127.0.0.1:8080` al nodo de kind por su propia capa de red, que suma latencia y
variación que no son del sistema. Además, Locust instalado en cada portátil son versiones
distintas, y en Windows con Smart App Control ni siquiera se deja instalar.

## Decisión

Elegí **correr Locust 2.48.0 en un contenedor conectado a la red `kind`**, que entra por el
perímetro como cualquier cliente (`http://andino-control-plane:30080`, el NodePort de Traefik),
frente a Locust instalado en la máquina contra `127.0.0.1:8080`, porque el requisito era medir el
sistema y no el reenvío de puertos del portátil, con la misma versión en todos lados (portátil y CI).

`scripts/carga.sh` lo empaqueta: tokens del emisor, `--csv-full-history` (historial por segundo,
que el caos usa para separar antes, durante y después) y un resumen frente al SLO con p50, p95 y
p99 por ruta, la carga y la duración (`scripts/resumen_carga.sh`). Con `ESTRICTO=1` sale con error
si no cumple (lo usa la verificación 12).

## Consecuencias

- Las mediciones de la CI y del portátil son comparables: misma imagen, misma ruta de red.
- **Costo:** la carga sale del mismo nodo que atiende, así que Locust y los servicios comparten
  CPU. **Mitigación:** los límites de CPU de cada pod (500m) acotan lo que el sistema puede usar,
  y Locust usa un solo proceso; con 200 usuarios el nodo no se satura.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Locust en Windows contra 127.0.0.1:8080 | Mide también el reenvío de Docker Desktop; versión distinta en cada máquina |
| Locust como Job dentro del clúster | Más manifiestos y sacar los informes del pod es más engorroso |
| k6 | Otra herramienta que aprender; el curso usa Locust |
