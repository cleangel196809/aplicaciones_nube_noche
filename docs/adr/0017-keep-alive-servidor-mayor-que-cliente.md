# ADR-0017 · El servidor mantiene la conexión más tiempo que quien lo llama

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autores:** Carlos Andrés Wilches Guerra (A06 y A10)
- **Relacionadas:** ADR-0003 (imagen de ms-confiabilidad)

## Contexto

En la primera carga de Locust (200 usuarios, 3 min) aparecieron errores sueltos que no venían de la
lógica de ningún servicio: `502 Bad Gateway` generados por Traefik y `503 «ms-pagos no disponible»`
entre servicios, 3 en 14 661 peticiones. La causa es una carrera conocida de HTTP keep-alive: uvicorn
cierra una conexión ociosa a los **5 s** (valor por defecto) y el cliente (Traefik con 90 s, httpx con
5 s) la reutiliza justo en ese instante. Un GET lo reintenta Go solo; un POST no.

## Decisión

Elegí que **siempre cierre primero el cliente**: Traefik cierra sus conexiones ociosas a los 30 s
(`--serversTransport.forwardingTimeouts.idleConnTimeout=30s`), httpx a los 30 s
(`keepalive_expiry`) y uvicorn las mantiene **65 s** (`--timeout-keep-alive 65` en ms-confiabilidad,
`timeout_keep_alive=65` en los simuladores). Lo preferí frente a reintentar los POST porque el
requisito era cero 5xx sin arriesgar cobros o reservas dobles.

## Consecuencias

- Con el cambio en los simuladores, la carga de 3 min pasó de 3 errores a 1 en 18 361 peticiones, y
  ese único 502 fue justo en ms-confiabilidad, que aún tenía el valor por defecto. Con el ajuste aquí
  la carga queda sin 5xx.
- **Costo:** cada pod puede tener más conexiones abiertas (hasta 65 s ociosas). **Mitigación:** el
  límite de memoria de 256 Mi sobra para cientos de sockets ociosos y el pool de httpx está acotado.
- Regla para el grupo: cualquier servicio nuevo detrás de Traefik debe usar keep-alive > 30 s.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Reintentar en el cliente | Un POST reintentado puede crear dos pedidos o dos reservas |
| Desactivar keep-alive | Una conexión TCP nueva por petición: más latencia y CPU |
| Dejar los valores por defecto | La carrera aparece con carga real, justo cuando más importa |
