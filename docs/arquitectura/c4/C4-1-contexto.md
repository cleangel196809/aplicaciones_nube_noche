# C4 · Nivel 1 · Contexto del sistema (v2, Parcial 2)

**Pregunta que responde:** ¿qué es MercadoAndino, quién lo usa, con qué sistemas habla y **quién controla la identidad**?
**Audiencia:** cliente, gerencia y cualquier persona no técnica.

**Cambios frente a la v1:** aparece **Keycloak** como sistema de identidad (todas las peticiones de negocio llevan un token) y un **operador de plataforma** que vigila la observabilidad. Los perfiles de prueba del realm (`ana.cliente`, `omar.operador`, `admin.mercado`) son los mismos de `CONVENCIONES-P2 §1`.

```mermaid
flowchart TB
    cliente(["👤 Cliente (web o app móvil)<br/><i>Persona · perfil «cliente»</i><br/>Consulta el catálogo sin sesión; compra, consulta y cancela con sesión"])
    operador(["👤 Operador de MercadoAndino<br/><i>Persona · perfil «operador»</i><br/>Mantiene catálogo e inventario, consulta pagos y la confiabilidad"])
    admin(["👤 Administrador<br/><i>Persona · perfil «admin»</i><br/>Operaciones restringidas: eliminar productos, borrar pedidos"])
    sre(["👤 Operador de plataforma<br/><i>Persona</i><br/>Vigila trazas, registros, métricas y SLO"])

    sistema["<b>MercadoAndino</b><br/><i>Sistema de software (en alcance)</i><br/>Microservicios detrás de un perímetro único: catálogo con disponibilidad real,<br/>reserva antes de confirmar, autorización del pago, compra y cancelación en un paso"]

    keycloak["<b>Keycloak</b> · realm mercadoandino<br/><i>Sistema de identidad</i><br/>Emite tokens JWT RS256 con ámbitos y publica su clave pública (JWKS)"]
    git[("GitHub<br/><i>Sistema externo</i><br/>Código y config-repo")]
    pasarela["Pasarela de pagos<br/><i>Sistema externo · FUERA DE ALCANCE</i><br/>ms-pagos la simula con PAGOS_MONTO_MAXIMO"]

    cliente -->|"Inicia sesión y obtiene un token"| keycloak
    operador -->|"Inicia sesión"| keycloak
    admin -->|"Inicia sesión"| keycloak
    cliente -->|"Compra y cancela con<br/>Authorization: Bearer (HTTPS/JSON)"| sistema
    operador -->|"Ajusta existencias, consulta pagos<br/>(Bearer)"| sistema
    admin -->|"Elimina productos y pedidos<br/>(Bearer)"| sistema
    sistema -->|"Valida la firma de cada token<br/>con la clave pública (JWKS)"| keycloak
    sistema -->|"Lee la configuración por perfil"| git
    sre -->|"Consulta Grafana :3000"| sistema
    sistema -.->|"Autorizaría cobros<br/>(trabajo futuro)"| pasarela

    classDef persona fill:#08427b,stroke:#052e56,color:#fff
    classDef enAlcance fill:#1168bd,stroke:#0b4884,color:#fff
    classDef externo fill:#999999,stroke:#6b6b6b,color:#fff
    classDef identidad fill:#6a1b9a,stroke:#4a126b,color:#fff
    classDef futuro fill:#ffffff,stroke:#999999,color:#666,stroke-dasharray:5 5
    class cliente,operador,admin,sre persona
    class sistema enAlcance
    class git externo
    class keycloak identidad
    class pasarela futuro
```

**Leyenda:** azul oscuro = persona · azul = sistema en alcance · morado = identidad · gris = externo · punteado = fuera de alcance.

## Notas

- **Confianza cero:** que el perímetro haya dejado pasar una petición no la hace confiable. Cada servicio valida el token por sí mismo contra el JWKS de Keycloak ([ADR-005](../adr/ADR-005-jwt-rs256-jwks.md)).
- La **pasarela de pagos** sigue punteada: el código de `ms-pagos` no llama a ningún sistema externo. Ver la divergencia R2 en [`revision-cruzada-p2.md`](../revision-cruzada-p2.md).
- El catálogo es **público** para lectura: la app muestra productos sin iniciar sesión.
