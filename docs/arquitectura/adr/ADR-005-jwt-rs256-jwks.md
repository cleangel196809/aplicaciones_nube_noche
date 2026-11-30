# ADR-005 · Tokens JWT RS256 validados en cada servicio con el JWKS de Keycloak

- **Estado:** aceptada
- **Fecha:** 2026-11-28
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** `docs/SEGURIDAD.md` (riesgos API1, API2, API5)

## Contexto

En el Parcial 1 cualquiera que llegara al puerto 8004 podía autorizar o anular un pago. El Parcial 2 exige identidad (quién hace cada operación queda en la auditoría) y autorización por permiso (un operador no puede cancelar pedidos). Hay seis servicios en Python que deben aplicar las mismas reglas, y Keycloak (A08) emite los tokens.

## Alternativas consideradas

1. **Sesión con estado en el servidor** (cookie + tabla de sesiones).
   - A favor: revocación inmediata.
   - En contra: cada servicio tendría que consultar una base de sesiones compartida en **cada** petición: un punto central de falla y de latencia; contradice ADR-004.
2. **JWT firmado con secreto compartido (HS256).**
   - A favor: simple, sin descargar claves.
   - En contra: el **mismo secreto sirve para verificar y para firmar**: cualquier servicio comprometido puede fabricar tokens de administrador; hay que distribuir y rotar el secreto en seis lugares.
3. **JWT firmado con clave privada RSA (RS256), verificado con la clave pública publicada (JWKS).**
   - A favor: solo Keycloak puede firmar; los servicios solo verifican; la clave pública se descarga y se cachea, y la rotación es transparente (`kid`).
   - En contra: un token emitido es válido hasta que expira (revocación no inmediata); hay que fijar el algoritmo o un atacante puede enviar `alg=none` o confundir HS256 con la clave pública.
4. **Validar solo en el perímetro (Traefik) y confiar en la red interna.**
   - A favor: un solo lugar de validación.
   - En contra: cualquier servicio alcanzable dentro de la red queda expuesto (OWASP API2); el ámbito de cada operación lo conoce el servicio, no el perímetro.

## Decisión

**JWT RS256 con JWKS (alternativa 3), validado por cada servicio (confianza cero):**

- `algorithms=["RS256"]` **fijo**: lo que el token declare en su cabecera no se consulta.
- Se exigen `exp`, `iat`, `iss`, `aud` y `sub`; emisor y audiencia salen de la configuración.
- La clave pública se descarga del JWKS y se guarda en caché 300 s.
- Los permisos van en la reclamación `scope` y se comprueban con una **fábrica** `requiere_ambito("pagos:autorizar")`, declarada una vez por operación.
- 401 = no sé quién eres (con `WWW-Authenticate: Bearer`). 403 = sé quién eres, pero no tienes el ámbito.
- Cuando un servicio actúa **en nombre del usuario**, reenvía el mismo token (ms-pagos → ms-inventario). Las cuentas de servicio (`svc-pagos`) solo se usan para tareas sin usuario.
- `seguridad_activa=false` solo se acepta en `local` y `test`: en `dev`/`prod` el servicio **no arranca** (fallo temprano).

## Consecuencias

**Positivas**
- Validación local, sin llamar a Keycloak en cada petición: si Keycloak cae, los tokens ya emitidos siguen funcionando hasta su expiración.
- `autorizada_por` y `anulada_por` salen del `sub` firmado, imposibles de falsificar desde el cuerpo de la petición.
- Los ataques `alg=none`, HS256 con la clave pública, token expirado, audiencia o emisor ajenos y firma de otra clave responden 401 (seis pruebas).

**Negativas**
- Revocación no inmediata: un token robado vale hasta `exp` (se mitiga con vida corta, 5 a 15 min).
- Si Keycloak rota la clave y el JWKS en caché está viejo, puede haber 401 durante hasta 300 s (PyJWKClient vuelve a descargar ante un `kid` desconocido).
- El reloj de cada contenedor importa (`exp`, `iat`).

**Trabajo futuro:** autorización a nivel de objeto (solo el dueño cancela su pedido, extensión de A04); intercambio de tokens (*token exchange*) para que cada salto reduzca los ámbitos.

## Evidencia en el repositorio

- `servicios/ms-pagos/app/seguridad.py` (RS256 fijo, `require`, JWKS con caché) · `app/dependencias.py` (`requiere_ambito`, 401/403).
- `servicios/ms-pagos/tests/test_seguridad_p2.py` (401 sin token, seis tokens inválidos, 403 por ámbito, `sub` en eventos, token reenviado solo a inventario, seguridad no se apaga en dev/prod).
