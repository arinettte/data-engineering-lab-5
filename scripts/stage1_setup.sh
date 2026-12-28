#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
start_log stage1_setup

DATASET=${DATASET:-$HOME/rustfs-lab/dataset/it_vacancies_2024.csv}
[[ -f "$DATASET" ]] || { echo "CSV не найден: $DATASET"; exit 1; }
size=$(stat -c %s "$DATASET")
[[ "$size" == 847619384 ]] || { echo "Неверный размер CSV: $size"; exit 1; }

minikube -p "$PROFILE" version
minikube -p "$PROFILE" status
docker version
k version
k get nodes -o wide
k describe nodes > outputs/nodes_initial.txt
k get storageclass
k top nodes || true
docker inspect minikube --format 'Memory={{.HostConfig.Memory}} NanoCPUs={{.HostConfig.NanoCpus}} CpuQuota={{.HostConfig.CpuQuota}} CpuPeriod={{.HostConfig.CpuPeriod}}'
df -h / /mnt/c /mnt/d

elapsed "Сборка образа"
docker build -t data-engineering-lab-5:local .
docker image inspect data-engineering-lab-5:local --format '{{.Id}}'
minikube -p "$PROFILE" image load data-engineering-lab-5:local

k create namespace "$NS" --dry-run=client -o yaml | k apply -f -
kl delete pod lab5-data --ignore-not-found --wait=true
kl apply -f manifests/input.yaml
kl wait --for=condition=Ready pod/lab5-data --timeout=180s
elapsed "Копирование CSV в PVC ($size Б)"
kl exec -i lab5-data -- sh -c 'cat > /data/input.tmp && mv /data/input.tmp /data/input.csv' < "$DATASET"
local_hash=$(sha256sum "$DATASET" | awk '{print $1}')
remote_hash=$(kl exec lab5-data -- sha256sum /data/input.csv | awk '{print $1}')
echo "local_sha256=$local_hash"
echo "pvc_sha256=$remote_hash"
[[ "$local_hash" == "$remote_hash" ]] || { echo "Ошибка копирования"; exit 1; }
kl get pods,pvc -o wide
elapsed "Подготовка завершена"
