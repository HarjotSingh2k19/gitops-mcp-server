CLUSTER := gitops-mcp-dev

.PHONY: up down demo status prometheus prometheus-forward

up:           ## create the kind cluster
	kind create cluster --config kind-config.yaml

demo:         ## deploy the demo workloads
	kubectl apply -f demo-workloads.yaml

PROM_CHART_VERSION := 31.0.2

prometheus:   ## install a small Prometheus into the monitoring namespace
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
	helm upgrade --install prometheus prometheus-community/prometheus \
		--version $(PROM_CHART_VERSION) --namespace monitoring --create-namespace \
		-f prometheus-values.yaml --wait --timeout 5m

prometheus-forward:  ## expose Prometheus on http://localhost:9090
	kubectl -n monitoring port-forward svc/prometheus-server 9090:80

status:       ## show demo pods
	kubectl get pods -n demo

down:         ## delete the kind cluster
	kind delete cluster --name $(CLUSTER)
