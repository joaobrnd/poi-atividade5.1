#!/usr/bin/env bash
# Executa UM experimento: uma aplicacao sob uma politica de provisionamento.
# Executar DENTRO da VM.
#
# Uso: ./scripts/05-executar-experimento.sh <app> <politica> [perfil]
#   app      cpu | memory | io
#   politica base (sem autoscaling) | h1 | h2 (HPA) | v1 | v2 (VPA)
#   perfil   niveis (padrao) | calibracao
# Variaveis opcionais: ESCALA (encurta o teste, ex. 0.5), RPS_MAX (calibracao),
#                      INTERVALO (coleta, padrao 10 s), BASE_URL.
#
# Saida em resultados/<app>/<politica>/ :
#   cluster.csv      metricas do cluster a cada INTERVALO segundos
#   k6.csv.gz        cada requisicao do k6 (tempo de resposta, status, op)
#   k6-resumo.json   resumo do k6 (p95, vazao, erros)
#   meta.json        parametros do experimento
#   eventos.txt, autoscaler.txt   eventos do namespace e describe do HPA/VPA
set -euo pipefail

APP=${1:?app: cpu|memory|io}
POL=${2:?politica: base|h1|h2|v1|v2}
PERFIL=${3:-niveis}
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
NS=poi
SVC="${APP}-service"
INTERVALO=${INTERVALO:-10}
ESCALA=${ESCALA:-1}

case $APP in
  cpu)    BASE_YAML="$RAIZ/k8s/10-cpu-deployment.yaml";    KIND=deployment ;;
  memory) BASE_YAML="$RAIZ/k8s/20-memory-deployment.yaml"; KIND=deployment ;;
  io)     BASE_YAML="$RAIZ/k8s/30-io-statefulset.yaml";    KIND=statefulset ;;
  *) echo "app invalida"; exit 1 ;;
esac
case $POL in
  base) POL_YAML="" ;;
  h1) POL_YAML="$RAIZ/k8s/autoscaling/hpa/${APP}-h1-conservadora.yaml" ;;
  h2) POL_YAML="$RAIZ/k8s/autoscaling/hpa/${APP}-h2-agressiva.yaml" ;;
  v1) POL_YAML="$RAIZ/k8s/autoscaling/vpa/${APP}-v1-recreate.yaml" ;;
  v2) POL_YAML="$RAIZ/k8s/autoscaling/vpa/${APP}-v2-inplace.yaml" ;;
  *) echo "politica invalida"; exit 1 ;;
esac

SAIDA="$RAIZ/resultados/$APP/$POL"
[ "$PERFIL" = calibracao ] && SAIDA="$RAIZ/resultados/$APP/calibracao"
mkdir -p "$SAIDA"

# Niveis de demanda da aplicacao (loadtest/niveis.env)
source "$RAIZ/loadtest/niveis.env"
UP=$(echo "$APP" | tr a-z A-Z)
eval "RPS_BAIXO=\${${UP}_RPS_BAIXO}; RPS_MEDIO=\${${UP}_RPS_MEDIO}; RPS_ALTO=\${${UP}_RPS_ALTO}"

echo ">>> [1/5] Restaurando o estado base de $SVC (sem HPA/VPA, recursos originais)"
# HPA e VPA nunca ficam ativos juntos no mesmo workload: ambos reagiriam a
# CPU/memoria e brigariam entre si. Cada experimento parte do estado base.
kubectl delete hpa,vpa -n $NS -l app=$SVC --ignore-not-found
kubectl apply -f "$BASE_YAML"
kubectl rollout restart $KIND/$SVC -n $NS
kubectl rollout status $KIND/$SVC -n $NS --timeout=300s
echo "    aguardando 60 s para o metrics-server ter amostras dos pods novos"
sleep 60

if [ -n "$POL_YAML" ]; then
  echo ">>> [2/5] Aplicando a politica $POL: $(basename "$POL_YAML")"
  kubectl apply -f "$POL_YAML"
  sleep 20
  kubectl get hpa,vpa -n $NS -l app=$SVC
else
  echo ">>> [2/5] Politica base: nenhum autoscaler"
fi

echo ">>> [3/5] Iniciando a coleta de metricas do cluster (a cada ${INTERVALO}s)"
python3 "$RAIZ/scripts/coletar_metricas.py" "$SVC" "$SAIDA/cluster.csv" "$INTERVALO" &
COLETOR=$!
trap 'kill $COLETOR 2>/dev/null || true' EXIT
sleep "$INTERVALO"

INICIO=$(date +%s)
echo ">>> [4/5] Teste de carga k6 (perfil=$PERFIL, rps=$RPS_BAIXO/$RPS_MEDIO/$RPS_ALTO, escala=$ESCALA)"
K6_ENV=(-e APP="$APP" -e PERFIL="$PERFIL" -e ESCALA="$ESCALA"
        -e RPS_BAIXO="$RPS_BAIXO" -e RPS_MEDIO="$RPS_MEDIO" -e RPS_ALTO="$RPS_ALTO"
        -e RPS_MAX="${RPS_MAX:-100}")
[ -n "${BASE_URL:-}" ] && K6_ENV+=(-e BASE_URL="$BASE_URL")
if command -v k6 >/dev/null; then
  k6 run "${K6_ENV[@]}" --out csv="$SAIDA/k6.csv.gz" \
     --summary-export="$SAIDA/k6-resumo.json" "$RAIZ/loadtest/carga.js" || true
else
  # Sem k6 instalado: roda a imagem oficial. --network host para alcancar
  # os NodePorts publicados em localhost.
  docker run --rm --network host --user "$(id -u):$(id -g)" \
    -v "$RAIZ/loadtest:/scripts:ro" -v "$SAIDA:/out" \
    grafana/k6:latest run "${K6_ENV[@]}" --out csv=/out/k6.csv.gz \
    --summary-export=/out/k6-resumo.json /scripts/carga.js || true
fi
FIM=$(date +%s)

echo ">>> [5/5] Encerrando a coleta e salvando eventos"
sleep "$INTERVALO"
kill $COLETOR 2>/dev/null || true; wait $COLETOR 2>/dev/null || true
kubectl get events -n $NS --sort-by=.lastTimestamp > "$SAIDA/eventos.txt" || true
{ kubectl describe hpa -n $NS -l app=$SVC; kubectl describe vpa -n $NS -l app=$SVC; } \
  > "$SAIDA/autoscaler.txt" 2>/dev/null || true
cat > "$SAIDA/meta.json" <<EOF
{"app": "$APP", "politica": "$POL", "perfil": "$PERFIL", "escala": $ESCALA,
 "rps_baixo": "$RPS_BAIXO", "rps_medio": "$RPS_MEDIO", "rps_alto": "$RPS_ALTO",
 "inicio": $INICIO, "fim": $FIM, "intervalo_coleta": $INTERVALO}
EOF

kubectl delete hpa,vpa -n $NS -l app=$SVC --ignore-not-found
echo ">>> Concluido: $SAIDA"
ls -la "$SAIDA"
