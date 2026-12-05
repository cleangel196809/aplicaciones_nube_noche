# ADR-0007 · Cada servicio pide su propio token con client_credentials y con lo mínimo

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0006 (Keycloak simulado), ADR-0009 (secretos)

## Contexto

ms-pedidos llama a inventario (reservar y liberar) y a pagos (autorizar y anular); ms-pagos y
bff-web consultan inventario. Había que decidir con qué identidad viajan esas llamadas internas.

## Decisión

Elegí **que cada servicio pida su token con `client_credentials`, con una cuenta de servicio que
solo tiene lo que necesita**, frente a reenviar el token del usuario, porque el requisito era el
mínimo privilegio: el token de ana.cliente (`pedidos:crear pedidos:leer pedidos:cancelar`) no debe
servir para reservar inventario directamente, y si se filtra el secreto de un servicio, el daño
queda acotado a sus ámbitos.

| Cuenta de servicio | Ámbitos |
|---|---|
| ms-pedidos | `inventario:leer inventario:reservar pagos:autorizar pagos:anular` |
| ms-pagos | `inventario:leer` |
| bff-web | `inventario:leer` |

## Consecuencias

- Inventario y pagos ven en `sub` y `azp` del token QUÉ servicio llama, y le exigen el ámbito
  exacto de cada operación (sin `inventario:reservar` no hay reserva, sea quien sea).
- El contrato de Pact fija que pedidos llama a inventario con un `Bearer` con forma de JWT; el
  verificador del proveedor lo cambia por uno firmado con los ámbitos de pedidos.
- **Costo:** un secreto más por servicio y una llamada extra al emisor. **Mitigación:** el
  secreto se genera al desplegar y cada servicio recibe solo el suyo (ADR-0009); el token se
  guarda y se reutiliza hasta 30 s antes de vencer (`TokenDeServicio` en `simulador/comun.py`),
  así que no hay una llamada al emisor por petición.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Reenviar el token del usuario | El usuario necesitaría ámbitos internos (`inventario:reservar`): demasiado poder |
| Llamadas internas sin token | Cualquier pod del clúster podría reservar o anular pagos |
| mTLS con service mesh | Fuera de alcance del curso (sin service mesh) |
