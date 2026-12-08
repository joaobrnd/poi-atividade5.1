#!/usr/bin/env bash
# Demonstracao em sala: aplica uma politica e mostra o autoscaler reagindo.
# Uso: ./scripts/07-demo-sala.sh <app> <h1|h2|v1|v2>
# Em outro terminal, gere carga curta:
#   ESCALA=0.3 ./scripts/05-executar-experimento.sh <app> <politica>
# (ou rode este script enquanto o 05 executa e apenas observe)
set -euo pipefail
APP=${1:?app}; POL=${2:?politica}; SVC="$APP-service"
echo "== Componentes"
kubectl get pods -n kube-system | grep -E 'metrics-server|vpa-'
echo "== Objetos de autoscaling de $SVC"
kubectl get hpa,vpa -n poi -l app=$SVC
case $POL in
  h*) watch -n 5 "kubectl get hpa -n poi -l app=$SVC; echo; kubectl top pods -n poi -l app=$SVC; echo; kubectl get pods -n poi -l app=$SVC -o wide" ;;
  v*) watch -n 5 "kubectl get vpa -n poi -l app=$SVC; echo; kubectl top pods -n poi -l app=$SVC; echo; \
       kubectl get pods -n poi -l app=$SVC -o custom-columns=POD:.metadata.name,CPU_REQ:.status.containerStatuses[0].resources.requests.cpu,MEM_REQ:.status.containerStatuses[0].resources.requests.memory,RESTARTS:.status.containerStatuses[0].restartCount,INICIO:.status.startTime" ;;
esac
