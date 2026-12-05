# ADR-0006 · Un emisor de tokens simulado en lugar de Keycloak real dentro de kind

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0004 (simuladores), ADR-0007 (client_credentials), ADR-0009 (secretos)

## Contexto

Todos los servicios validan JWT RS256 contra el JWKS de Keycloak: firma, `iss`, `aud`, `exp` y
ámbitos. Keycloak real en kind pesa casi 1 GB de RAM, tarda más de un minuto en arrancar y necesita
importar el reino. En la CI, con otros 25 pods y Locust, compite por la memoria del nodo.

## Decisión

Elegí **un emisor simulado** (`simulador/emisor.py`, imagen `keycloak-sim`) que publica las mismas
rutas que usa Keycloak (`/realms/mercadoandino/.well-known/openid-configuration`,
`.../protocol/openid-connect/certs` y `.../token`) y firma RS256 con una llave de 2048 bits que
nace al arrancar, frente a Keycloak real, porque el requisito era probar la seguridad de NUESTROS
servicios (401 sin token, 403 sin ámbito, rechazo de HS256 y `alg=none`), no al proveedor de
identidad.

## Consecuencias

- Los servicios no saben que es simulado: solo conocen la URL del JWKS y el emisor (ConfigMap).
  Cambiar a Keycloak real es cambiar la imagen de `keycloak.yaml` e importar el reino.
- Ninguna contraseña está en el código ni en la imagen: las de los usuarios de prueba y los
  secretos de los clientes llegan del Secret `keycloak-secret` (ADR-0009). Una cuenta sin
  credencial queda deshabilitada, y la comparación usa `hmac.compare_digest`.
- La verificación 6 del e2e pasa con él (401 con `WWW-Authenticate` y 403 con un token sin ámbito).
- **Costo:** no hay consola, ni refresh tokens, ni rotación de llaves; si el pod se reinicia, cambia
  el `kid`. **Mitigación:** los servicios usan `PyJWKClient`, que vuelve a pedir el JWKS cuando llega
  un `kid` que no conoce, y el token dura 300 s.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Keycloak real en kind | Memoria y arranque: hace lenta y frágil la CI; queda para la integración de A08 |
| Tokens HS256 con un secreto compartido | Cualquiera con el secreto fabrica tokens; el Parcial 2 lo prohíbe |
| Apagar la seguridad en kind | La verificación 6 no probaría nada |
