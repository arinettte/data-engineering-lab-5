#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
start_log stage2_memory

# Одинаковый алгоритм и CPU; меняется только limit памяти.
run_data_job lab5-oom local oom.csv 32 64
if wait_job lab5-oom; then
    capture_job lab5-oom
    echo "Job неожиданно завершился успешно; OOMKilled не получен"
    exit 1
fi
capture_job lab5-oom
pod=$(pod_for lab5-oom)
reason=$(kl get pod "$pod" -o jsonpath='{.status.containerStatuses[0].state.terminated.reason}')
code=$(kl get pod "$pod" -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}')
echo "reason=$reason exitCode=$code"
[[ "$reason" == OOMKilled ]] || { echo "Остановка не по памяти"; exit 1; }

run_data_job lab5-calibrate local calibration.csv 32 1536
run_checked lab5-calibrate
pod=$(pod_for lab5-calibrate)
cat "logs/$pod.log"
cgroup_limit=$(sed -n 's/^memory_limit_bytes=//p' "logs/$pod.log" | tail -1)
if [[ "$cgroup_limit" != "$((1536 * 1024 * 1024))" ]]; then
    echo "Лимит cgroup не соответствует манифесту калибровки: $cgroup_limit"
    echo "Нужна проверка пути cgroup перед подбором лимита"
    exit 1
fi
peak=$(sed -n 's/^memory_peak_bytes=//p' "logs/$pod.log" | tail -1)
[[ "$peak" =~ ^[0-9]+$ ]] && (( peak > 0 )) || {
    echo "Нет измеренного пика cgroup; подбор лимита невозможен"
    exit 1
}
# Запас 25%, затем округление вверх до 16 МиБ.
unit=$((16 * 1024 * 1024))
limit=$(( ((peak * 5 + 4 * unit - 1) / (4 * unit)) * 16 ))
(( limit >= 80 )) || limit=80
# При повторном запуске можно увеличить запас, но не уменьшать измеренный предел.
if [[ -n "${LIMIT_MIB:-}" ]]; then
    [[ "$LIMIT_MIB" =~ ^[1-9][0-9]*$ ]] && (( LIMIT_MIB >= limit )) || {
        echo "LIMIT_MIB должен быть числом >= $limit"; exit 1;
    }
    limit=$LIMIT_MIB
fi
echo "peak_bytes=$peak; calculated_limit_mib=$limit"
printf 'peak_bytes=%s\nlimit_mib=%s\n' "$peak" "$limit" > outputs/memory_limit.txt
run_data_job lab5-fit local local_pairs.csv 32 "$limit"
run_checked lab5-fit
pod=$(pod_for lab5-fit)
cat "logs/$pod.log"
kl exec lab5-data -- cat /data/local_pairs.csv > results/local_pairs.csv
python3 verify.py results/local_pairs.csv
elapsed "Эксперимент с памятью завершён"
