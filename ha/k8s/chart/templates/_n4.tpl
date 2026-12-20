{{/* Only the route agent runs as a native sidecar. Owner checks still see
     exactly active and backup in spec.containers and status.containerStatuses. */}}
{{- define "lab.n4.configure" -}}
{{- $ha := .root.Values.n4PathHA -}}
{{- $peer := ternary "upf" "smf" (eq .name "smf") -}}
{{- if .spec.hostNetwork }}{{ fail "N4 needs a private Pod network namespace" }}{{ end -}}
{{- $dir := printf "/opt/cndifp/n4/%s/%s" .root.Release.Namespace .root.Release.Name -}}
{{- $sockets := dict "name" "n4-control" "hostPath" (dict "path" $dir "type" "DirectoryOrCreate") -}}
{{- $binary := dict "name" "n4-agent-bin" "hostPath" (dict "path" $ha.agentBinary "type" "File") -}}
{{- $_ := set .spec "volumes" (concat (default list .spec.volumes) (list $sockets $binary)) -}}
{{- if eq .name "smf" -}}
{{- range .spec.containers -}}
{{- $mount := dict "name" "n4-control" "mountPath" "/run/n4" "readOnly" true -}}
{{- $_ := set . "volumeMounts" (append (default list .volumeMounts) $mount) -}}
{{- end -}}
{{- end -}}
{{- $agents := include "lab.n4.init" (dict "ha" $ha "name" .name "local" (index $ha .name) "peer" (index $ha $peer)) | fromYamlArray -}}
{{- $_ := set .spec "initContainers" (concat (default list .spec.initContainers) $agents) -}}
{{- end -}}

{{- define "lab.n4.init" -}}
- name: n4-routes
  image: {{ .ha.image | quote }}
  imagePullPolicy: Never
  securityContext:
    runAsUser: 0
    allowPrivilegeEscalation: false
    capabilities:
      drop: ["ALL"]
      add: ["NET_ADMIN"]
  volumeMounts:
    - name: n4-control
      mountPath: /run/n4
  command:
    - /bin/sh
    - -ec
    - |
      chmod 700 /run/n4
      command -v ping
      ip -j -4 route show >/dev/null
      ip -o -4 addr show dev net2 | grep -F "inet $1/24 "
      ip -o -4 addr show dev net3 | grep -F "inet $2/24 "
      ip addr replace "$3/32" dev lo
      # Prevent fallback to eth0 if link-down removes the managed /32.
      ip route replace unreachable 10.206.0.0/24
      ip route replace "$4/32" via "$5" dev net2 src "$3"
    - n4-init
  args: {{ list .local.a .local.b .local.endpoint .peer.endpoint .peer.a | toJson }}
- name: n4-route-agent
  restartPolicy: Always
  image: {{ .ha.image | quote }}
  imagePullPolicy: Never
  command: ["/n4-route-agent"]
  args:
    - -socket
    - /run/n4/{{ .ha.upf.endpoint }}.{{ .name }}.sock
    - -local
    - {{ .local.endpoint | quote }}
    - -peer
    - {{ .peer.endpoint | quote }}
    - -via-a
    - {{ .peer.a | quote }}
    - -via-b
    - {{ .peer.b | quote }}
  startupProbe:
    exec:
      command: ["/bin/sh", "-ec", "test -S /run/n4/{{ .ha.upf.endpoint }}.{{ .name }}.sock"]
    periodSeconds: 1
    failureThreshold: 15
  securityContext:
    runAsUser: 0
    allowPrivilegeEscalation: false
    readOnlyRootFilesystem: true
    capabilities:
      drop: ["ALL"]
      add: ["NET_ADMIN", "NET_RAW"]
  volumeMounts:
    - name: n4-control
      mountPath: /run/n4
    - name: n4-agent-bin
      mountPath: /n4-route-agent
      readOnly: true
{{- end -}}
