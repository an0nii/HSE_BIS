#!/usr/bin/env bash
# Демонстрационный скрипт HW3:
# 1) очищает старый индекс,
# 2) строит индекс префиксов/wildcard,
# 3) запускает примеры префиксных и wildcard-запросов,
# 4) выполняет бенчмарк.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Предпочитаем Python из виртуального окружения.
VENV_PY="/Users/antonbarabulya/projects/.venv/bin/python"
if [[ -x "$VENV_PY" ]]; then
  PYTHON_BIN="${PYTHON_BIN:-$VENV_PY}"
else
  # Резервный вариант, если venv отсутствует.
  PYTHON_BIN="${PYTHON_BIN:-python3}"
fi

DOCS_DIR="$ROOT_DIR/demo_docs"
INDEX_DIR="$ROOT_DIR/demo_index_cli"

echo "Docs: $DOCS_DIR"
echo "Index: $INDEX_DIR"

# Удаляем предыдущий индекс, чтобы запуск был чистым.
rm -rf "$INDEX_DIR"

# Строим индекс: term_index + kgram_index.
# --k 3: используем 3-граммы для wildcard.
"$PYTHON_BIN" "$ROOT_DIR/main.py" build "$DOCS_DIR" "$INDEX_DIR" --compact --flush-every 1 --memtable-max 1 --k 3

echo
# Цикл префиксных запросов:
# - простые (ко, со, дер)
# - более специфичные (коте)
# - русские/латинские термы (пти, lsm, хеш)
for q in "ко" "кот" "коте" "со" "пти" "дер" "lsm" "хеш"; do
  echo "Prefix query: $q"
  # Выполняем поиск по префиксу; || true не прерывает демо на пустом результате.
  "$PYTHON_BIN" "$ROOT_DIR/main.py" prefix "$INDEX_DIR" "$q" --k 3 || true
  echo
done

# Цикл wildcard-запросов (шаблоны со звездочкой).
# Добавлены более сложные шаблоны:
# - префиксный wildcard: ко*, пти*, соб*
# - инфиксный wildcard: *дерев*, *табл*, *шор*
# - латиница: l*, *lsm*
# - пустой результат: *zzz*
for q in "ко*" "*дерев*" "*лис*" "пти*" "*табл*" "l*" "*lsm*" "соб*" "*шор*" "*zzz*"; do
  echo "Wildcard query: $q"
  # Выполняем wildcard-поиск через k-gram кандидаты + финальную фильтрацию.
  "$PYTHON_BIN" "$ROOT_DIR/main.py" wildcard "$INDEX_DIR" "$q" --k 3 || true
  echo
done

echo "Benchmark"
# Замеряем время построения и выполнения наборов prefix/wildcard запросов.
"$PYTHON_BIN" "$ROOT_DIR/benchmarks.py" "$DOCS_DIR" "$ROOT_DIR/demo_index_bench_cli" \
  --prefix-queries ко кот коте со пти дер lsm хеш \
  --wildcard-queries "ко*" "*дерев*" "*лис*" "пти*" "*табл*" "l*" "*lsm*" "соб*" "*шор*" "*zzz*"

echo
