# ms-pagos · Proyecto final. Requiere: docker, kind, kubectl (y bash: en Windows, Git Bash o WSL).
#   make cluster      crea el clúster kind "andino" y el namespace
#   make desplegar    construye, carga y aplica (base, simuladores de prueba y ms-pagos)
#   make probar       pruebas con cobertura de ramas >= 80 %
#   make calidad      ruff, mypy, bandit y pip-audit
#   make evidencias   rollout/undo con carga, caos, Locust, circuito y readiness -> evidencias/
VERSION ?= 1.0.0
IMAGEN  := mercadoandino/ms-pagos:$(VERSION)
PRUEBAS := mercadoandino/pruebas-pagos:1.0.0
CLUSTER ?= andino
NS      ?= mercadoandino

.PHONY: imagen imagen-pruebas cluster secretos desplegar probar calidad evidencias limpiar

imagen:
	docker build --build-arg VERSION=$(VERSION) -t $(IMAGEN) .
	docker image ls mercadoandino/ms-pagos

imagen-pruebas:
	docker build -f pruebas-k8s/Dockerfile -t $(PRUEBAS) .

cluster:
	kind create cluster --name $(CLUSTER) --wait 120s
	kubectl create namespace $(NS) --dry-run=client -o yaml | kubectl apply -f -

# Contraseña aleatoria en cada clúster: nunca queda en Git ni en la imagen.
secretos:
	@CLAVE=$$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'); \
	kubectl -n $(NS) create secret generic pagos-db-secret --from-literal=POSTGRES_PASSWORD=$$CLAVE --dry-run=client -o yaml | kubectl apply -f - ; \
	kubectl -n $(NS) create secret generic ms-pagos-secret --from-literal=PAGOS_URL_BD=postgresql+psycopg://pagos:$$CLAVE@pagos-db:5432/pagos --dry-run=client -o yaml | kubectl apply -f -

desplegar: imagen imagen-pruebas
	kind load docker-image $(IMAGEN) $(PRUEBAS) --name $(CLUSTER)
	@kubectl -n $(NS) get secret ms-pagos-secret >/dev/null 2>&1 || $(MAKE) secretos
	kubectl -n $(NS) apply -f k8s/base-datos.yaml
	kubectl -n $(NS) rollout status statefulset/pagos-db --timeout=180s
	kubectl -n $(NS) apply -f k8s/pruebas/simuladores.yaml
	kubectl -n $(NS) apply -f k8s/configmap.yaml -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/pdb.yaml
	kubectl -n $(NS) rollout status deploy/ms-pagos --timeout=180s
	kubectl -n $(NS) get deploy,pods,svc -o wide

probar:
	uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-report=term-missing --cov-fail-under=80
	uv run pytest -q -p randomly

calidad:
	uv run ruff check . && uv run ruff format --check .
	uv run mypy app
	uv run bandit -q -r app -c pyproject.toml
	uv run pip-audit

evidencias:
	bash scripts/evidencias-k8s.sh

limpiar:
	kind delete cluster --name $(CLUSTER)
