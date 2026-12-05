# MercadoAndino · Parcial 3: de cero a clúster con dos comandos.
#
#   make cluster      crea kind (Kubernetes 1.36) con el perímetro en http://127.0.0.1:8080
#   make desplegar    construye las imágenes, las carga, genera secretos y despliega todo
#   make probar       pruebas con cobertura de ramas (ms-confiabilidad, simuladores y transversales)
#   make e2e          las 12 verificaciones de integración (scripts/e2e-k8s.sh)
#   make carga        Locust: 200 usuarios, 3 minutos, por el perímetro (informe en reportes/)
#   make caos         experimentos de caos con registro en reportes/
#   make limpiar      borra el clúster
#
# En Windows se corre desde Git Bash (PowerShell no entiende estas recetas).
# Servicio real o simulado: si existe servicios/<svc>/k8s/kustomization.yaml se despliega el real;
# si no, su simulador (tests/simuladores/sistema). Así nadie espera a nadie para integrar.

SHELL := bash
.SHELLFLAGS := -euo pipefail -c
CLUSTER     ?= andino
NS          ?= mercadoandino
VERSION     ?= 1.0.0
KIND_NODO   ?= kindest/node:v1.36.4
LOCUST      ?= locustio/locust:2.48.0
UV_IMAGEN   ?= ghcr.io/astral-sh/uv:0.13.7-python3.13-trixie-slim
USUARIOS    ?= 200
DURACION    ?= 3m
# En la CI las imágenes ya vienen construidas y escaneadas por trivy: make desplegar CONSTRUIR=no
CONSTRUIR   ?= si
SIM         := tests/simuladores/sistema
# servicio:puerto del contrato (sección 7 del enunciado)
SERVICIOS   := ms-catalogo:8001 ms-inventario:8002 ms-pedidos:8003 ms-pagos:8004 bff-web:8080 ms-confiabilidad:8005
NOMBRES     := $(foreach s,$(SERVICIOS),$(firstword $(subst :, ,$(s))))
IMAGENES    := $(foreach n,$(NOMBRES),mercadoandino/$(n):$(VERSION)) mercadoandino/keycloak-sim:$(VERSION)
# Ruta del repo que entiende Docker (en Git Bash `pwd -W` da C:/...; en Linux no existe y se usa pwd)
RAIZ_DOCKER := $(shell pwd -W 2>/dev/null || pwd)

.PHONY: imagen imagenes cluster desplegar secretos probar probar-contenedor e2e carga caos estado limpiar

# ---------- Imágenes (versión fija, nunca latest) ----------
imagen imagenes:
	@for par in $(SERVICIOS); do \
	  svc=$${par%%:*}; puerto=$${par##*:}; \
	  if [ -f servicios/$$svc/k8s/kustomization.yaml ]; then \
	    echo ">> $$svc: servicio real"; \
	    docker build -q -t mercadoandino/$$svc:$(VERSION) servicios/$$svc >/dev/null; \
	  else \
	    echo ">> $$svc: simulador"; \
	    docker build -q --build-arg SERVICIO=$$svc --build-arg PUERTO=$$puerto \
	      -t mercadoandino/$$svc:$(VERSION) $(SIM) >/dev/null; \
	  fi; \
	done
	@echo ">> keycloak: simulador del emisor de tokens"
	@docker build -q --build-arg SERVICIO=keycloak --build-arg PUERTO=8090 \
	  -t mercadoandino/keycloak-sim:$(VERSION) $(SIM) >/dev/null
	@docker image ls --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep '^mercadoandino/' | sort

# ---------- Clúster ----------
cluster:
	@if kind get clusters 2>/dev/null | grep -qx '$(CLUSTER)'; then \
	  echo "El clúster $(CLUSTER) ya existe (make limpiar para empezar de cero)"; \
	else \
	  kind create cluster --name $(CLUSTER) --image $(KIND_NODO) --config k8s/kind.yaml --wait 120s; \
	fi
	kubectl config use-context kind-$(CLUSTER)

secretos:
	NS=$(NS) bash scripts/crear_secretos.sh

desplegar: $(if $(filter no,$(CONSTRUIR)),,imagen)
	kubectl config use-context kind-$(CLUSTER)
	kind load docker-image --name $(CLUSTER) $(IMAGENES)
	kubectl apply -f k8s/namespace.yaml
	kubectl apply -f k8s/metrics-server/
	kubectl apply -f k8s/plataforma/
	$(MAKE) --no-print-directory secretos
	kubectl apply -n $(NS) -f $(SIM)/k8s/keycloak.yaml
	@for svc in $(NOMBRES); do \
	  if [ -f servicios/$$svc/k8s/kustomization.yaml ]; then \
	    kubectl apply -k servicios/$$svc/k8s; \
	  else \
	    kubectl apply -n $(NS) -f $(SIM)/k8s/$$svc.yaml; \
	  fi; \
	done
	kubectl -n $(NS) rollout status deploy/traefik deploy/otel-collector deploy/tempo deploy/keycloak --timeout=180s
	@for svc in $(NOMBRES); do kubectl -n $(NS) rollout status deploy/$$svc --timeout=300s; done
	kubectl -n kube-system rollout status deploy/metrics-server --timeout=180s
	kubectl -n $(NS) get deploy

estado:
	kubectl -n $(NS) get deploy,pods,svc,hpa,pdb -o wide

# ---------- Pruebas ----------
# Deterministas: orden fijo y, en CI, también orden aleatorio
probar:
	cd servicios/ms-confiabilidad && uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80
	cd $(SIM) && uv run pytest -q -p no:randomly --cov=simulador --cov-branch --cov-fail-under=80
	cd tests && uv run pytest -q -p no:randomly

# Windows con Smart App Control bloquea DLL sin firma: las mismas pruebas en un contenedor Linux
probar-contenedor:
	@for d in servicios/ms-confiabilidad $(SIM) tests; do \
	  echo ">> $$d"; \
	  MSYS_NO_PATHCONV=1 docker run --rm -v "$(RAIZ_DOCKER):/repo" -w /repo/$$d \
	    -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e UV_LINK_MODE=copy $(UV_IMAGEN) \
	    sh -c "uv sync --frozen -q && uv run pytest -q -p no:randomly -p no:cacheprovider"; \
	done

e2e:
	NS=$(NS) bash scripts/e2e-k8s.sh

# ---------- Carga y caos (resultados en reportes/, que no se versiona) ----------
# Locust corre en un contenedor dentro de la red "kind" y entra por el perímetro como un cliente más
carga:
	CLUSTER=$(CLUSTER) LOCUST=$(LOCUST) bash scripts/carga.sh $(USUARIOS) $(DURACION) carga

caos:
	NS=$(NS) CLUSTER=$(CLUSTER) LOCUST=$(LOCUST) bash scripts/caos.sh

limpiar:
	kind delete cluster --name $(CLUSTER)
