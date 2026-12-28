#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

PROFILE=minikube
NS=lab5
mkdir -p logs outputs results
k() { minikube -p "$PROFILE" kubectl -- --context="$PROFILE" "$@"; }
kl() { k -n "$NS" "$@"; }

start_log() {
    exec > >(tee "outputs/$1.txt") 2>&1
    SECONDS=0
}
elapsed() { echo "t=${SECONDS}s | $*"; }

delete_job() {
    kl delete job "$1" --ignore-not-found --cascade=foreground --wait=true --timeout=120s
}
pod_for() {
    kl get pods -l "batch.kubernetes.io/job-name=$1" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null
}
wait_pod() {
    local job=$1 pod
    for ((i=0; i<60; i++)); do
        pod=$(pod_for "$job" || true)
        if [[ -n "$pod" ]]; then echo "$pod"; return 0; fi
        sleep 1
    done
    echo "Pod для $job не создан" >&2
    return 1
}
wait_job() {
    local name=$1 timeout=${2:-1800} start=$SECONDS state
    while (( SECONDS - start < timeout )); do
        state=$(kl get job "$name" -o jsonpath='{.status.conditions[?(@.type=="Complete")].status} {.status.conditions[?(@.type=="Failed")].status}')
        if [[ "$state" == "True "* ]]; then elapsed "$name: Complete"; return 0; fi
        if [[ "$state" == *" True" ]]; then elapsed "$name: Failed"; return 1; fi
        sleep 2
    done
    elapsed "$name: timeout"
    return 1
}
capture_job() {
    local name=$1 pod
    kl get job "$name" -o yaml > "outputs/$name.job.yaml" || true
    kl get pods -l "batch.kubernetes.io/job-name=$name" -o wide | tee "outputs/$name.pods.txt" || true
    kl describe job "$name" > "outputs/$name.describe.txt" || true
    for pod in $(kl get pods -l "batch.kubernetes.io/job-name=$name" -o name); do
        pod=${pod#pod/}
        kl describe pod "$pod" > "outputs/$pod.describe.txt" || true
        kl get pod "$pod" -o yaml > "outputs/$pod.pod.yaml" || true
        kl logs "$pod" --all-containers=true > "logs/$pod.log" 2>&1 || true
    done
    kl get events --sort-by=.metadata.creationTimestamp > "outputs/$name.events.txt" || true
}
run_data_job() {
    local name=$1 mode=$2 out=$3 req=$4 limit=$5 run=${6:-local}
    delete_job "$name"
    sed -e "s/__NAME__/$name/g" -e "s/__MODE__/$mode/g" \
        -e "s/__OUT__/$out/g" -e "s/__REQUEST__/$req/g" \
        -e "s/__LIMIT__/$limit/g" -e "s/__RUN__/$run/g" \
        manifests/job-data.yaml.in > "outputs/$name.manifest.yaml"
    kl apply -f "outputs/$name.manifest.yaml"
}
run_checked() {
    local name=$1 rc=0
    wait_job "$name" || rc=$?
    capture_job "$name"
    if (( rc != 0 )); then
        echo "См. outputs/$name* и logs/"; return "$rc"
    fi
}
