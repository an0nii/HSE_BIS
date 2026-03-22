#!/usr/bin/env bash
# Демонстрационный скрипт HW2:
# 1) очищает старый демо-индекс,
# 2) строит новый индекс,
# 3) выполняет примеры булевых запросов,
# 4) запускает бенчмарк.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Предпочитаем Python из локального venv, чтобы использовать установленные зависимости.
VENV_PY="/Users/antonbarabulya/projects/.venv/bin/python"
if [[ -x "$VENV_PY" ]]; then
  PYTHON_BIN="${PYTHON_BIN:-$VENV_PY}"
else
  # Фолбэк на системный python3, если venv недоступен.
  PYTHON_BIN="${PYTHON_BIN:-python3}"
fi

DOCS_DIR="$ROOT_DIR/demo_docs_long"
INDEX_DIR="$ROOT_DIR/demo_index_cli"

echo "Docs: $DOCS_DIR"
echo "Index: $INDEX_DIR"

# Удаляем старый индекс, чтобы демонстрация всегда была воспроизводимой.
rm -rf "$INDEX_DIR"

# Строим индекс по demo_docs_long.
# --compact: принудительная компакция в конце,
# --flush-every 1 / --memtable-max 1: чаще создаются SSTable, нагляднее работа LSM.
"$PYTHON_BIN" "$ROOT_DIR/main.py" build "$DOCS_DIR" "$INDEX_DIR" --compact --flush-every 1 --memtable-max 1

echo

echo "Query: кот AND молоко"
# Пример простого AND-запроса.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "кот AND молоко" || true

echo
echo "Query: (дерево OR деревья) AND данные"
# Пример OR + AND со скобками.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "(дерево OR деревья) AND данные" || true

echo
echo "Query: (кот OR собака) AND NOT птица"
# Пример запроса с отрицанием NOT.
"$PYTHON_BIN" "$ROOT_DIR/main.py" query "$INDEX_DIR" "(кот OR собака) AND NOT птица" || true

echo
echo "Benchmark"
# Запускаем сравнительный бенчмарк сценариев A/B/D на том же наборе документов.
"$PYTHON_BIN" "$ROOT_DIR/benchmarks.py" "$DOCS_DIR" "$ROOT_DIR/demo_index_bench_cli" \
  --queries "кот AND молоко;(дерево OR деревья) AND данные;(кот OR собака) AND NOT птица"

echo
