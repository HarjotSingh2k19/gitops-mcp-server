CLUSTER := gitops-mcp-dev

.PHONY: up down demo status

up:           ## create the kind cluster
	kind create cluster --config kind-config.yaml

demo:         ## deploy the demo workloads
	kubectl apply -f demo-workloads.yaml

status:       ## show demo pods
	kubectl get pods -n demo

down:         ## delete the kind cluster
	kind delete cluster --name $(CLUSTER)
