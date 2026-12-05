# Atajos de ms-confiabilidad (A06). El sistema completo se levanta con el Makefile de la raíz.
IMAGEN    ?= mercadoandino/ms-confiabilidad:1.0.0
CLUSTER   ?= andino
NS        ?= mercadoandino
KIND_NODO ?= kindest/node:v1.36.4
UV_IMAGEN ?= ghcr.io/astral-sh/uv:0.13.7-python3.13-trixie-slim
# Con el kind.yaml de la raíz (llega con A10) el clúster publica el perímetro en 127.0.0.1:8080.
# En la rama de A06 sola ese archivo no existe: se crea el clúster igual, sin ese puerto.
KIND_CONFIG := $(wildcard ../../k8s/kind.yaml)

.PHONY: imagen cluster secretos desplegar probar probar-aleatorio calidad probar-contenedor carga caos

imagen:
	docker build -t $(IMAGEN) .

cluster:
	kind create cluster --name $(CLUSTER) --image $(KIND_NODO) $(if $(KIND_CONFIG),--config $(KIND_CONFIG))
	kubectl create namespace $(NS)

secretos:
	bash scripts/crear_secretos.sh

desplegar: imagen secretos
	kind load docker-image $(IMAGEN) --name $(CLUSTER)
	kubectl apply -k k8s
	kubectl -n $(NS) rollout status statefulset/confiabilidad-bd --timeout=180s
	kubectl -n $(NS) rollout status deploy/ms-confiabilidad --timeout=180s

# Deterministas: el mismo resultado en orden fijo y en orden aleatorio
probar:
	uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80

probar-aleatorio:
	uv run pytest -q -p randomly

calidad:
	uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run bandit -q -r app && uv run pip-audit

# Para Windows con Smart App Control (bloquea DLL sin firma): las pruebas corren en Linux
probar-contenedor:
	docker run --rm -v "$(CURDIR):/app" -w /app -e UV_PROJECT_ENVIRONMENT=/tmp/venv $(UV_IMAGEN) \
	  sh -c "uv sync --frozen -q && uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80"

# Carga y caos se corren contra el SISTEMA COMPLETO (Keycloak, Traefik y los demás servicios), así que
# viven en la raíz: Locust en un contenedor dentro de la red de kind (en Windows, Smart App Control
# bloquea las DLL de Locust nativo) y el experimento E3 de caos es el de este servicio.
carga:
	$(MAKE) -C ../.. carga

caos:
	$(MAKE) -C ../.. caos
