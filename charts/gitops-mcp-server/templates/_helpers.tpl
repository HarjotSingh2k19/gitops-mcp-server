{{- define "gitops-mcp-server.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "gitops-mcp-server.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "gitops-mcp-server.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "gitops-mcp-server.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "gitops-mcp-server.selectorLabels" -}}
app.kubernetes.io/name: {{ include "gitops-mcp-server.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "gitops-mcp-server.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "gitops-mcp-server.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/*
Host header values clients may use. A Service on port 80 is reached WITHOUT a port in
the Host header, so each name is listed bare and with a wildcard port.
*/}}
{{- define "gitops-mcp-server.allowedHosts" -}}
{{- $fullname := include "gitops-mcp-server.fullname" . -}}
{{- $names := list $fullname (printf "%s.%s" $fullname .Release.Namespace) (printf "%s.%s.svc" $fullname .Release.Namespace) (printf "%s.%s.svc.cluster.local" $fullname .Release.Namespace) "localhost" "127.0.0.1" -}}
{{- $hosts := list -}}
{{- range $names -}}
{{- $hosts = append $hosts . -}}
{{- $hosts = append $hosts (printf "%s:*" .) -}}
{{- end -}}
{{- range .Values.config.extraAllowedHosts -}}
{{- $hosts = append $hosts . -}}
{{- end -}}
{{- join "," $hosts -}}
{{- end -}}

{{/* Fail early, with a clear message, instead of producing a broken release. */}}
{{- define "gitops-mcp-server.validate" -}}
{{- if not .Values.auth.existingSecret -}}
{{- fail "auth.existingSecret is required: name of a Secret holding the bearer token (key auth.tokenKey)" -}}
{{- end -}}
{{- if not .Values.config.allowedNamespaces -}}
{{- fail "config.allowedNamespaces must list at least one namespace" -}}
{{- end -}}
{{- range .Values.config.allowedNamespaces -}}
{{- if not (trim (toString .)) -}}
{{- fail "config.allowedNamespaces contains an empty entry" -}}
{{- end -}}
{{- end -}}
{{- if and .Values.image.digest (not (regexMatch "^sha256:[a-f0-9]{64}$" .Values.image.digest)) -}}
{{- fail "image.digest must look like sha256:<64 lowercase hex characters>" -}}
{{- end -}}
{{- if and .Values.config.writesEnabled (not .Values.rbac.allowScale) -}}
{{- fail "config.writesEnabled=true needs rbac.allowScale=true, otherwise every scale call would be denied by Kubernetes" -}}
{{- end -}}
{{- end -}}
