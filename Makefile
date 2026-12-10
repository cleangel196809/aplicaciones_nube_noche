KUBE_CONTEXT ?= kind-andino
GRUPO_KUSTOMIZE ?=
export KUBE_CONTEXT

.PHONY: imagen cluster desplegar probar smoke e2e
imagen:
	pwsh -NoProfile -File scripts/p3-kind.ps1 -Action Image

cluster:
	pwsh -NoProfile -File scripts/p3-kind.ps1 -Action Cluster

desplegar: imagen
	pwsh -NoProfile -File scripts/p3-kind.ps1 -Action Deploy
	kubectl --context "$(KUBE_CONTEXT)" apply -k k8s/observabilidad
ifneq ($(strip $(GRUPO_KUSTOMIZE)),)
	kubectl --context "$(KUBE_CONTEXT)" apply -k "$(GRUPO_KUSTOMIZE)"
endif

probar:
	uv run --directory servicios/ms-catalogo --locked pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80

smoke:
	bash scripts/e2e-k8s.sh --catalogo

e2e:
	bash scripts/e2e-k8s.sh --completo
