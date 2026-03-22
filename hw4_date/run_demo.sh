#!/usr/bin/env bash
# Демонстрационный скрипт HW4:
# 1) чистит старый индекс,
# 2) строит date-aware индекс с метаданными дат,
# 3) выполняет примеры запросов date/valid/appeared и комбинированный булев запрос,
# 4) запускает бенчмарк.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Используем Python из venv, чтобы точно были доступны зависимости.
VENV_PY="/Users/antonbarabulya/projects/.venv/bin/python"
if [[ -x "$VENV_PY" ]]; then
	PYTHON_BIN="${PYTHON_BIN:-$VENV_PY}"
else
	# Фолбэк на системный python3.
	PYTHON_BIN="${PYTHON_BIN:-python3}"
fi

DOCS_DIR="$ROOT_DIR/demo_docs"
DATES_FILE="$ROOT_DIR/demo_dates.json"
INDEX_DIR="$ROOT_DIR/demo_index_cli"

echo "Docs: $DOCS_DIR"
echo "Dates: $DATES_FILE"
echo "Index: $INDEX_DIR"

# Удаляем прошлый индекс для воспроизводимости результата.
rm -rf "$INDEX_DIR"

# Строим индекс по документам + JSON с датами.
# --compact и маленькие flush/memtable параметры делают поведение LSM наглядным.
"$PYTHON_BIN" "$ROOT_DIR/main.py" build "$DOCS_DIR" "$INDEX_DIR" --dates-file "$DATES_FILE" --compact --flush-every 1 --memtable-max 1

echo
echo "Query: date:[2024-01-01 TO 2024-12-31]"
# Поиск по одиночному полю date в диапазоне.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "date:[2024-01-01 TO 2024-12-31]" || true

echo
echo "Query: valid:[2024-01-01 TO 2024-12-31]"
# Документы, чьи интервалы жизни пересекаются с диапазоном.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "valid:[2024-01-01 TO 2024-12-31]" || true

echo
echo "Query: appeared:[2024-01-01 TO 2024-12-31]"
# Документы, у которых start_date попал в диапазон.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "appeared:[2024-01-01 TO 2024-12-31]" || true

echo
echo "Query: (собака OR лиса) AND date:[2024-01-01 TO 2024-12-31]"
# Комбинированный булев запрос: термы + фильтр по диапазону date.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "(собака OR лиса) AND date:[2024-01-01 TO 2024-12-31]" || true

echo
echo "Benchmark"
# Замеряем время построения и основных классов date-запросов.
"$PYTHON_BIN" "$ROOT_DIR/benchmarks.py" "$DOCS_DIR" "$ROOT_DIR/demo_index_bench_cli"

echo
