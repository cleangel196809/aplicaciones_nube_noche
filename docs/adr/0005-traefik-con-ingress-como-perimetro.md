# ADR-0005 · Traefik con objetos Ingress estándar como perímetro del clúster de integración

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0002 (kind), ADR-0017 (keep-alive). La decisión final «Ingress frente a
  Gateway API» es de A09 y puede reemplazar a esta.

## Contexto

Locust, el e2e y cualquier cliente tienen que entrar por UNA puerta (`http://127.0.0.1:8080`) y
llegar a seis servicios y a Keycloak por prefijo de ruta. El balanceador de A09 aún no estaba, y
sin perímetro las verificaciones 5 y 6 («compra por el perímetro», «sin token y ámbito
insuficiente») no se pueden probar.

## Decisión

Elegí **Traefik v3.8 leyendo objetos `Ingress` estándar** (`k8s/plataforma/traefik.yaml` y
`rutas.yaml`) frente a ingress-nginx o Gateway API, porque el requisito era un perímetro que se
instale con un `kubectl apply`, sin CRD, y con rutas que cualquier controlador entienda. Traefik
corre con un ServiceAccount que solo lee Ingress, Services y EndpointSlices del namespace.

## Consecuencias

- Los servicios son ClusterIP: desde fuera solo se llega por Traefik (NodePort 30080).
- El transporte de Traefik cierra conexiones ociosas a los 30 s, antes que uvicorn (65 s): ya no
  aparecen 502 por reusar una conexión que el servidor estaba cerrando (ADR-0017).
- Registro de acceso en JSON: cada petición del perímetro queda auditada.
- **Costo:** el Ingress estándar no tiene pesos por ruta (canario) ni límite de tasa; eso queda en
  anotaciones propias de Traefik. **Mitigación:** los backends son Services normales, así que
  pasar a `HTTPRoute` (Gateway API) no toca ningún servicio; esa decisión es de A09.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| ingress-nginx | Retirado por SIG Network en marzo de 2026: ya no recibe parches de seguridad |
| Gateway API (Traefik o Envoy Gateway) | Necesita instalar los CRD; es la decisión de A09 y queda como extensión |
| Un NodePort por servicio | Seis puertos abiertos y ningún punto único de control ni de auditoría |
