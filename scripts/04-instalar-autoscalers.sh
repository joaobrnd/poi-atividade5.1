#!/usr/bin/env bash
# Instalacao do Metrics Server (pre-requisito do HPA e do VPA) e do
# Vertical Pod Autoscaler - executar DENTRO da VM, com o cluster no ar.
set -euo pipefail

VPA_VERSAO="1.8.1"   # VPA 1.8.x suporta Kubernetes 1.36-1.38 (cluster: v1.37)

echo ">>> 1. Metrics Server (addon do Minikube)"
# O HPA le CPU/memoria dos pods pela API metrics.k8s.io, servida pelo
# metrics-server. O VPA usa a mesma API para montar o historico de consumo.
minikube addons enable metrics-server
kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s

echo ">>> aguardando a API metrics.k8s.io responder (pode levar ~1 min)"
until kubectl top pods -n poi >/dev/null 2>&1; do sleep 10; done
kubectl top nodes
kubectl top pods -n poi

echo ">>> 2. Vertical Pod Autoscaler ${VPA_VERSAO}"
# O VPA nao vem com o Kubernetes: sao 3 componentes (recommender, updater e
# admission-controller) + CRDs, instalados pelo script oficial vpa-up.sh.
sudo apt-get install -y git openssl >/dev/null
DIR="$HOME/autoscaler"
if [ ! -d "$DIR" ]; then
  git clone --depth 1 --branch "vertical-pod-autoscaler-${VPA_VERSAO}" \
    https://github.com/kubernetes/autoscaler.git "$DIR"
fi
( cd "$DIR/vertical-pod-autoscaler" && ./hack/vpa-up.sh )

kubectl -n kube-system rollout status deployment/vpa-recommender --timeout=180s
kubectl -n kube-system rollout status deployment/vpa-updater --timeout=180s
kubectl -n kube-system rollout status deployment/vpa-admission-controller --timeout=180s

echo ">>> 3. Verificacao"
kubectl get pods -n kube-system | grep -E 'metrics-server|vpa-'
kubectl api-resources | grep -i verticalpodautoscaler
kubectl get --raw /apis/metrics.k8s.io/v1beta1 >/dev/null && echo "metrics.k8s.io OK"

# Redimensionamento in-place (usado pela politica VPA V2 - InPlaceOrRecreate):
# o feature gate InPlacePodVerticalScaling vem habilitado por padrao desde o
# Kubernetes 1.33, entao nao exige configuracao extra no cluster v1.37.
kubectl version | head -2
