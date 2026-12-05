# ADR-0010 · Imágenes etiquetadas por el SHA del commit y nunca con latest

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0012 (tubería con puertas)

## Contexto

`latest` está prohibido (F1 «Insuficiente») y además no dice QUÉ código corre: dos despliegues con
la misma etiqueta pueden ser imágenes distintas. El contrato de despliegue del enunciado fija
`mercadoandino/<svc>:1.0.0` para los manifiestos de kind.

## Decisión

Elegí **etiquetar en la CI por el SHA completo del commit**
(`ghcr.io/<dueño>/<servicio>:<sha>`) frente a versiones semánticas a mano o `latest`, porque el
requisito era poder decir, para cualquier imagen publicada, de qué commit salió y que la misma
imagen escaneada sea la que se despliega.

- La etapa «imágenes» construye cada imagen UNA vez, la escanea con trivy, la publica por SHA (solo
  en push, nunca desde un PR) y le pone el alias del contrato `mercadoandino/<svc>:1.0.0` para
  pasársela a la etapa de kind. No se vuelve a construir en el medio.
- La etapa «reglas» falla si algún manifiesto o Dockerfile usa una imagen sin versión o con `latest`.
- Las imágenes base también van con versión fija (`python:3.13-alpine3.23`, `traefik:v3.8.0`...).

## Consecuencias

- Del SHA se llega al commit, al PR y a la corrida que la probó; el resumen de la corrida lista
  cada imagen con su uid, su tamaño y su `docker history`.
- **Costo:** el SHA no es legible para una persona y el `1.0.0` local se sobrescribe en cada
  `make imagen` (en kind hay que hacer `rollout restart` para que tome la nueva). **Mitigación:**
  el SHA se usa donde importa la trazabilidad (registro); para producción se desplegaría por SHA o
  por digest `@sha256:` y no por `1.0.0` (deuda declarada en `docs/PRODUCCION.md`).

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| `latest` | Prohibido, y no dice qué código corre |
| Solo versión semántica a mano | Se olvida subirla; dos builds distintos terminan con la misma versión |
| Digest `@sha256:` en los manifiestos | Lo más seguro, pero rompe el contrato `1.0.0` que usan los compañeros en kind |
