#!/usr/bin/env bash
# Сбор ДС-1 «Инвентаризация кластера».
# Результат: JSON-выгрузки объектов кластера и отчёт kube-bench в datasets/DS1/.
set -euo pipefail

KUBECTL="${KUBECTL:-kubectl}"
OUT="$(cd "$(dirname "$0")/.." && pwd)/datasets/DS1"
mkdir -p "$OUT"

echo "== Версии компонентов =="
$KUBECTL version -o json > "$OUT/version.json" 2>/dev/null || true
$KUBECTL get --raw='/version' > "$OUT/apiserver-version.json" 2>/dev/null || true

echo "== Объекты кластера =="
$KUBECTL get nodes -o json > "$OUT/nodes.json"
$KUBECTL get pods -A -o json > "$OUT/pods.json"
$KUBECTL get deployments -A -o json > "$OUT/deployments.json"
$KUBECTL get services -A -o json > "$OUT/services.json"
$KUBECTL get serviceaccounts -A -o json > "$OUT/serviceaccounts.json"
$KUBECTL get rolebindings -A -o json > "$OUT/rolebindings.json"
$KUBECTL get clusterrolebindings -o json > "$OUT/clusterrolebindings.json"
$KUBECTL get clusterroles -o json > "$OUT/clusterroles.json"

echo "== kube-bench (CIS Kubernetes Benchmark) =="
$KUBECTL apply -f https://raw.githubusercontent.com/aquasecurity/kube-bench/main/job.yaml
$KUBECTL wait --for=condition=complete job/kube-bench -n default --timeout=300s
$KUBECTL logs job/kube-bench -n default > "$OUT/kube-bench.txt" || \
  $KUBECTL logs -l app=kube-bench -n default > "$OUT/kube-bench.txt"
$KUBECTL delete job kube-bench -n default --ignore-not-found=true

echo "Готово: $OUT"
