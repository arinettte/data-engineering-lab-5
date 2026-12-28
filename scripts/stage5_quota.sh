#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
start_log stage5_quota
kq() { k -n lab5-quota "$@"; }

k create namespace lab5-quota --dry-run=client -o yaml | k apply -f -
kq delete pod lab5-quota-a lab5-quota-b --ignore-not-found --wait=true
kq apply -f manifests/quota.yaml
for name in lab5-quota-a lab5-quota-b; do
    sed "s/__NAME__/$name/g" manifests/pod-quota.yaml.in > "outputs/$name.manifest.yaml"
done
ready=0
for ((i=0; i<60; i++)); do
    hard=$(kq get resourcequota lab5-budget -o jsonpath='{.status.hard.requests\.cpu}')
    used=$(kq get resourcequota lab5-budget -o jsonpath='{.status.used.requests\.cpu}')
    if [[ "$hard" == "1" && "$used" == "0" ]]; then ready=1; break; fi
    sleep 1
done
(( ready )) || { echo "Quota controller пока не обновил status"; exit 1; }
kq create -f outputs/lab5-quota-a.manifest.yaml
kq wait --for=condition=Ready pod/lab5-quota-a --timeout=120s
elapsed "Первый Pod принят: requests.cpu = 700m"
kq describe resourcequota lab5-budget | tee outputs/quota-before.txt
if kq create -f outputs/lab5-quota-b.manifest.yaml 2>&1 | tee outputs/quota-rejection.txt; then
    echo "Второй Pod неожиданно принят"; exit 1
fi
grep -qi 'exceeded quota' outputs/quota-rejection.txt || { echo "Отказ не связан с квотой"; exit 1; }
elapsed "Второй Pod отклонён: quota exceeded"
kq get pods -o wide
kq delete pod lab5-quota-a --wait=true
# Admission и ResourceQuota controller могут обновлять status асинхронно.
released=0
for ((i=0; i<60; i++)); do
    used=$(kq get resourcequota lab5-budget -o jsonpath='{.status.used.requests\.cpu}')
    if [[ "$used" == "0" ]]; then released=1; break; fi
    sleep 1
done
(( released )) || { echo "Квота пока не освободилась"; exit 1; }
kq describe resourcequota lab5-budget | tee outputs/quota-released.txt
kq create -f outputs/lab5-quota-b.manifest.yaml
kq wait --for=condition=Ready pod/lab5-quota-b --timeout=120s
elapsed "После освобождения квоты второй Pod принят"
kq get pods -o wide | tee outputs/quota-after.pods.txt
kq describe resourcequota lab5-budget | tee outputs/quota-after.txt
kq get events --sort-by=.metadata.creationTimestamp > outputs/quota.events.txt
