CLUSTER := gitops-mcp-dev

.PHONY: up down demo status prometheus prometheus-forward argocd argocd-app argocd-forward mcp-gitops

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

ARGOCD_CHART_VERSION := 10.20.4

argocd:       ## install a trimmed Argo CD into the argocd namespace
	helm repo add argo https://argoproj.github.io/argo-helm
	helm upgrade --install argocd argo/argo-cd \
		--version $(ARGOCD_CHART_VERSION) --namespace argocd --create-namespace \
		-f argocd-values.yaml --wait --timeout 8m

argocd-app:   ## deploy the guestbook demo application through Argo CD
	kubectl apply -f argocd-demo-app.yaml

argocd-forward:  ## expose Argo CD on http://localhost:8081
	kubectl -n argocd port-forward svc/argocd-server 8081:80

mcp-gitops:  ## deploy gitops-mcp-server through Argo CD (needs the image loaded and the mcp-secrets Secret)
	kubectl apply -f argocd-mcp-app.yaml

status:       ## show demo pods
	kubectl get pods -n demo

down:         ## delete the kind cluster
	kind delete cluster --name $(CLUSTER)
