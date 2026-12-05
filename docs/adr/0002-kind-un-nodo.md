# ADR-0002 · kind con un solo nodo y el perímetro solo en 127.0.0.1:8080

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0005 (Traefik), ADR-0018 (carga dentro de kind)

## Contexto

El entorno de evaluación es kind con Kubernetes 1.36 y el revisor tiene que levantar todo con
`make cluster && make desplegar` en su portátil. El sistema completo son unos 25 pods: seis
servicios con tres réplicas, la base de ms-confiabilidad, Keycloak, Traefik, el OTel Collector,
Tempo y metrics-server. La misma receta corre en GitHub Actions (4 vCPU y 16 GB).

## Decisión

Elegí **un solo nodo control-plane** (`k8s/kind.yaml`) frente a un control-plane con dos workers,
porque el requisito era que cualquier compañero lo levante en su portátil y que la CI lo aguante
con carga de Locust encima. Del nodo solo se publica el NodePort 30080 de Traefik, y solo en
`127.0.0.1:8080`: nadie de la red del portátil llega al clúster.

## Consecuencias

- Las 12 verificaciones de `scripts/e2e-k8s.sh` pasan en un nodo (12/12, 15/15 puntos) y la carga
  oficial de 200 usuarios cabe sin que el nodo se quede sin memoria.
- El namespace usa Pod Security Admission `restricted`: un pod que pida root se rechaza al crearse.
- **Costo:** no se puede probar la caída de un NODO, y los PodDisruptionBudget y la dispersión
  entre nodos no se ven de verdad (todas las réplicas viven en el mismo nodo). **Mitigación:** el
  caos se hace a nivel de pod (verificaciones 9 y 11, experimentos E1 y E3), que es lo que el
  enunciado pide; en un clúster real se agregaría `topologySpreadConstraints` por nodo.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| kind con 1 control-plane + 2 workers | Casi el doble de memoria; en la CI los kubelets compiten con la carga y suben el p95 |
| minikube o k3d | No son el entorno de evaluación; habría que justificar cada diferencia |
| Clúster en nube pública | Fuera de alcance del curso (y con costo) |
