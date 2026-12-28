# Лабораторная работа 5. Менеджеры ресурсов YARN и Mesos

Курс «Инженерия данных». Вариант из [ДЗ 3](https://github.com/arinettte/data-engineering-lab-3) — «Программист, разработчик на Go». Проверяются requests/limits, OOMKilled, параллельные Jobs, нехватка CPU, вытеснение по приоритету и квота namespace.

Используется исходный CSV (229 388 записей, 847 619 384 Б), алгоритм чтения чанков и нормализация навыков из ДЗ 3. В `reference/mr_pairs.csv` — эталон ДЗ 3, в `results/` сохраняются результаты новых запусков и скриншоты экспериментов.

[Отчёт по лабораторной работе](report/report_lab5.pdf) — ход экспериментов, скриншоты, результаты и сравнительный анализ YARN, Mesos и Kubernetes.

## Окружение

Ubuntu (WSL 2), Docker Desktop с WSL integration, Minikube 1.39.0, Kubernetes 1.37.0, containerd, Metrics Server, StorageClass `standard`. Все команды выполняются из корня проекта в Bash. Кластер должен быть запущен, профиль — `minikube`. Локальный образ загружается в Minikube без Docker Hub.

```bash
cd ~/projects/data-engineering-lab-5
minikube status
minikube kubectl -- get nodes
```

По умолчанию CSV берётся из `~/rustfs-lab/dataset/it_vacancies_2024.csv`. Другой путь: `DATASET=/path/to/file.csv bash scripts/stage1_setup.sh`. Docker-образ содержит только код и зависимости, без датасета.

## Порядок запуска

| шаг | команда | результат |
|---|---|---|
| 1 | `bash scripts/stage1_setup.sh` | сборка образа, PVC, копирование CSV и проверка SHA-256 |
| 2 | `bash scripts/stage2_memory.sh` | OOMKilled, пик памяти, подобранный лимит, локальный расчёт |
| 3 | `bash scripts/stage3_parallel.sh` | RustFS с четырьмя PVC, загрузка CSV, Indexed Job (13 чанков, до 4 одновременно), reducer, сверка |
| 4 | `bash scripts/stage4_scheduling.sh` | Pending / Insufficient cpu, PriorityClass и preemption |
| 5 | `bash scripts/stage5_quota.sh` | отказ по ResourceQuota и повторное создание Pod после освобождения квоты |

Запускать этапы по очереди. При ошибке сохранить вывод и остановиться, не переходить к следующему этапу. Для повторного запуска сначала скопировать имеющиеся журналы в отдельную папку: файлы одноимённых экспериментов перезаписываются.

### Детали реализации

- В этапе 2 выполняются три Job с различными лимитами памяти. Каждая последовательно обрабатывает чанки по 64 МиБ из PVC. Лимит 64 МиБ должен привести к OOMKilled; калибровка с 1536 МиБ читает `memory.peak` (для cgroup v1 — `memory.max_usage_in_bytes`). Рабочий лимит = пик + 25%, округлённый вверх до 16 МиБ, минимум 80 МиБ. Если повторный запуск снова остановлен по памяти, можно задать больший запас: `LIMIT_MIB=N bash scripts/stage2_memory.sh` (N — измеренный и обоснованный предел).
- RustFS разворачивается на четырёх отдельных PVC с тем же digest образа, что в ДЗ 2/3. Старые контейнеры не переносятся: исходный CSV загружается в новый бакет `hh-lake` внутри кластера и проверяется по SHA-256.
- Indexed Job читает непересекающиеся диапазоны CSV по логике ДЗ 3, учитывая многострочные описания. Mapper записывает счётчики в S3, reducer суммирует все 13 частей. Каждому запуску соответствует отдельный префикс S3. Проверяются все пары, включая топ-10.
- В этапе 4 короткие вспомогательные Jobs резервируют CPU через requests, но не создают искусственную вычислительную нагрузку. Размер заявки определяется по фактическому Allocatable и сумме текущих requests узла.
- Квота проверяется в отдельном namespace `lab5-quota`: два Pod запрашивают по 700m CPU при общем лимите requests.cpu=1.

При необходимости открыть консоль RustFS (в отдельном терминале):

```bash
minikube kubectl -- --context=minikube -n lab5 port-forward svc/rustfs 9000:9000 9001:9001
```

Консоль: http://localhost:9001. Для расчёта используется `http://rustfs:9000` внутри кластера — port-forward не требуется.

## Результаты

- При лимите 64 МиБ получен OOMKilled (exit code 137).
- Измеренный пик памяти — 1033,35 МиБ, подобранный лимит — 1296 МиБ.
- Все 13 mapper завершились успешно.
- Локальный и параллельный расчёты совпали с ДЗ 3 по всем 6767 парам навыков.
- Зафиксировано ожидание ресурсов CPU в течение 12 с.
- Подтверждено вытеснение низкоприоритетного Pod.
- Подтверждён отказ в создании Pod при превышении ResourceQuota.

## Файлы

| файл | назначение |
|---|---|
| `common.py`, `mapreduce.py` | настройки S3, отбор варианта, чтение чанков, подсчёт пар |
| `worker.py` | загрузка CSV, последовательный Job, mapper и reducer |
| `verify.py` | сверка результатов с ДЗ 3 |
| `manifests/` | манифесты и шаблоны; заполненные манифесты в `outputs/` |
| `scripts/` | команды проведения экспериментов |
| `logs/`, `outputs/`, `results/` | журналы Pod, выводы команд, CSV и скриншоты |
| `report/` | отчёт |

## Проверка и завершение

```bash
python3 -m unittest discover -s tests -v
python3 verify.py results/local_pairs.csv results/parallel_pairs.csv
```

Снять скриншоты и сохранить журналы перед остановкой кластера. `minikube stop` останавливает Minikube с сохранением его состояния. Для удаления только ресурсов лабораторной (включая CSV в PVC и результаты в S3) после сохранения локальных результатов:

```bash
minikube kubectl -- --context=minikube delete namespace lab5 lab5-quota --ignore-not-found
minikube kubectl -- --context=minikube delete priorityclass lab5-low lab5-high --ignore-not-found
```
