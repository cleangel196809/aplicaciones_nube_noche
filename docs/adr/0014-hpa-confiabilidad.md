# ADR-0014 · HPA de ms-confiabilidad: mínimo 3, máximo 6, al 70 % de la CPU pedida

- **Estado:** aceptada · **Fecha:** 2026-12-04 · **Autor:** Carlos Andrés Wilches Guerra (A06)
- **Relacionadas:** ADR-0013 (base propia)

## Contexto

El criterio F2 de A06 pide «HPA mínimo 3 y máximo 6». El servicio calcula su propia disponibilidad
suponiendo tres réplicas en paralelo; con menos, el número que publica dejaría de ser cierto.

## Decisión

Elegí **un HorizontalPodAutoscaler por CPU** (`averageUtilization: 70` sobre el request de 100m,
`minReplicas: 3`, `maxReplicas: 6`, bajada estabilizada 120 s) frente a réplicas fijas, porque el
requisito era absorber la carga de Locust sin sobredimensionar el clúster en reposo. La bajada lenta
evita subir y bajar en cada pico.

## Consecuencias

- En la primera carga de 200 usuarios (cuando el resto del sistema estaba lento) el HPA llevó el
  servicio a **6 réplicas** y lo bajó a 3 en unos 4 minutos. En el ensayo desde cero del 5 de
  diciembre (200 usuarios, 3 minutos) subió solo a 4, con la CPU al 74 %, y el p95 de sus rutas quedó
  entre 29 y 59 ms ([carga.txt](../evidencias/ms-confiabilidad/p3/carga.txt); `kubectl describe hpa
  ms-confiabilidad` guarda los eventos).
- **Costo:** depende de metrics-server (lo instala `make desplegar`) y reacciona con 30 a 60 s de
  retraso (muestreo de métricas + arranque del pod). **Mitigación:** el mínimo ya es 3, así que el
  retraso solo afecta picos por encima de lo que tres réplicas aguantan.
- Con el HPA, `kubectl get deploy` puede mostrar 4/4 o más justo después de una carga: la
  verificación 11 compara listas contra deseadas, no contra 3.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| 3 réplicas fijas | Cumple el mínimo pero no responde a la carga |
| Escalar por latencia o peticiones | Necesita métricas personalizadas (adaptador de Prometheus): más piezas |
| KEDA | Otra plataforma que instalar y mantener en kind solo para un servicio |
