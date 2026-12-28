#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
start_log stage3_parallel

# Локальные учебные ключи, секреты не выводим в журнал.
kl create secret generic lab5-s3 \
    --from-literal=S3_ACCESS_KEY="${S3_ACCESS_KEY:-rustfsadmin}" \
    --from-literal=S3_SECRET_KEY="${S3_SECRET_KEY:-rustfsadmin}" \
    --dry-run=client -o yaml | kl apply -f -
kl apply -f manifests/rustfs.yaml
if ! kl rollout status deployment/rustfs --timeout=300s; then
    kl describe pods -l app=rustfs > outputs/rustfs.describe.txt
    kl logs deployment/rustfs --all-containers=true > logs/rustfs.log 2>&1 || true
    exit 1
fi
kl get pods,pvc,svc
kl logs deployment/rustfs > logs/rustfs.log
elapsed "RustFS готов"
run_data_job lab5-upload upload unused.csv 128 1024
run_checked lab5-upload
cat "logs/$(pod_for lab5-upload).log"

# Уникальный префикс исключает чтение старых частичных результатов.
run=$(python3 -c 'import secrets; print(secrets.token_hex(6))')
size=$(kl exec lab5-data -- stat -c %s /data/input.csv)
completions=$(( (size + 67108863) / 67108864 ))
echo "run=$run; completions=$completions; parallelism=4"
echo "$run" > outputs/parallel_run.txt
delete_job lab5-map
sed -e "s/__COMPLETIONS__/$completions/g" -e "s/__RUN__/$run/g" \
    manifests/job-parallel.yaml.in > outputs/lab5-map.manifest.yaml
kl apply -f outputs/lab5-map.manifest.yaml

# Относительное время и количество одновременно работающих Pod.
(
    start=$SECONDS
    while true; do
        echo "t=$((SECONDS-start))s"
        kl get pods -l batch.kubernetes.io/job-name=lab5-map -o wide || true
        kl top pods -l batch.kubernetes.io/job-name=lab5-map || true
        sleep 2
    done
) > outputs/parallel_watch.txt 2>&1 &
watch_pid=$!
trap 'kill "$watch_pid" 2>/dev/null || true; wait "$watch_pid" 2>/dev/null || true' EXIT
rc=0
wait_job lab5-map || rc=$?
kill "$watch_pid" 2>/dev/null || true
wait "$watch_pid" 2>/dev/null || true
trap - EXIT
capture_job lab5-map
(( rc == 0 )) || exit "$rc"

run_data_job lab5-reduce reduce parallel_pairs.csv 128 768 "$run"
run_checked lab5-reduce
cat "logs/$(pod_for lab5-reduce).log"
kl exec lab5-data -- cat /data/parallel_pairs.csv > results/parallel_pairs.csv
python3 verify.py results/local_pairs.csv results/parallel_pairs.csv | tee outputs/verification.txt
elapsed "Параллельный расчёт завершён"
