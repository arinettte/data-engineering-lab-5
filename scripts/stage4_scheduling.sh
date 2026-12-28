#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
start_log stage4_scheduling

k apply -f manifests/priorities.yaml
k get priorityclass lab5-low lab5-high
for name in lab5-cpu-block lab5-cpu-wait lab5-low-job lab5-high-job; do
    delete_job "$name"
done

milli() {
    case "$1" in
        *m) echo "${1%m}" ;;
        *) echo "$(( $1 * 1000 ))" ;;
    esac
}
plan_cpu() {
    local label=$1 node capacity used free
    node=$(k get nodes -o jsonpath='{.items[0].metadata.name}')
    capacity=$(k get node "$node" -o jsonpath='{.status.allocatable.cpu}')
    k describe node "$node" > "outputs/cpu-$label.node.txt"
    used=$(awk '/^Allocated resources:/{section=1} section && $1=="cpu"{print $2; exit}' "outputs/cpu-$label.node.txt")
    [[ "$capacity" =~ ^[0-9]+m?$ && "$used" =~ ^[0-9]+m?$ ]] || {
        echo "Не удалось определить CPU requests"; return 1;
    }
    free=$(( $(milli "$capacity") - $(milli "$used") ))
    (( free >= 1500 )) || { echo "Недостаточно свободных CPU requests: ${free}m"; return 1; }
    blocker=$((free - 250))
    echo "allocatable=$capacity; allocated_requests=$used; free_requests=${free}m"
    echo "blocker_request=${blocker}m; target_request=1000m"
}
reservation() {
    local name=$1 cpu=$2 priority=$3 seconds=$4
    sed -e "s/__NAME__/$name/g" -e "s/__CPU__/$cpu/g" \
        -e "s/__PRIORITY__/$priority/g" -e "s/__SECONDS__/$seconds/g" \
        manifests/job-scheduling.yaml.in > "outputs/$name.manifest.yaml"
    kl apply -f "outputs/$name.manifest.yaml"
}

# Не сжигаем CPU: планировщик учитывает requests, а не загрузку.
echo "=== Нехватка CPU ==="
plan_cpu pending
reservation lab5-cpu-block "$blocker" lab5-low 900
blockpod=$(wait_pod lab5-cpu-block)
kl wait --for=condition=Ready "pod/$blockpod" --timeout=120s
elapsed "Блокирующая задача Running"
capture_job lab5-cpu-block

reservation lab5-cpu-wait 1000 lab5-low 15
waitpod=$(wait_pod lab5-cpu-wait)
start=$SECONDS
found=0
for ((i=0; i<60; i++)); do
    phase=$(kl get pod "$waitpod" -o jsonpath='{.status.phase}')
    kl get events --field-selector "involvedObject.name=$waitpod" > outputs/cpu-pending.events.txt
    if [[ "$phase" == Pending ]] && grep -qi 'Insufficient cpu' outputs/cpu-pending.events.txt; then
        found=1; break
    fi
    sleep 1
done
capture_job lab5-cpu-wait
(( found )) || { echo "Не получено Pending / Insufficient cpu"; exit 1; }
elapsed "Pending и Insufficient cpu подтверждены"
cat outputs/cpu-pending.events.txt
kl get pod "$waitpod" -o wide | tee outputs/cpu-pending.pod.txt
kl describe pod "$waitpod" > outputs/cpu-pending.describe.txt
sleep 5
elapsed "Освобождаем CPU requests"
delete_job lab5-cpu-block
kl wait --for=condition=PodScheduled "pod/$waitpod" --timeout=120s
echo "wait_observed_seconds=$((SECONDS-start))"
run_checked lab5-cpu-wait

echo "=== Вытеснение ==="
plan_cpu priority
reservation lab5-low-job "$blocker" lab5-low 900
lowpod=$(wait_pod lab5-low-job)
kl wait --for=condition=Ready "pod/$lowpod" --timeout=120s
elapsed "Низкоприоритетная задача Running: $lowpod"
capture_job lab5-low-job

reservation lab5-high-job 1000 lab5-high 30
elapsed "Создана высокоприоритетная Job"
highpod=$(wait_pod lab5-high-job)
kl wait --for=condition=PodScheduled "pod/$highpod" --timeout=120s
elapsed "Высокоприоритетная задача запланирована: $highpod"
# События жертвы сохраняются даже после удаления её Pod.
found=0
for ((i=0; i<30; i++)); do
    kl get events --field-selector "involvedObject.name=$lowpod" > outputs/preemption-victim.events.txt
    if grep -Eq 'Preempted|PreemptionByScheduler' outputs/preemption-victim.events.txt; then
        found=1; break
    fi
    kl get pod "$lowpod" -o yaml > outputs/preemption-victim.current.yaml 2>/dev/null || true
    if grep -q 'PreemptionByScheduler' outputs/preemption-victim.current.yaml; then
        found=1; break
    fi
    sleep 1
done
cat outputs/preemption-victim.events.txt
kl get events --sort-by=.metadata.creationTimestamp > outputs/preemption-all.events.txt
kl get pods -o wide | tee outputs/preemption-pods.txt
capture_job lab5-high-job
(( found )) || {
    echo "Не найдено явное свидетельство preemption. Проверьте события до повторного запуска."
    exit 1
}
elapsed "Вытеснение подтверждено"
# Job Controller может создать замену вытесненному Pod; удаляем только свою Job.
delete_job lab5-low-job
run_checked lab5-high-job
elapsed "Эксперименты с планированием завершены"
