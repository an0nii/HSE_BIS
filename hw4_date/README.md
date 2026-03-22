# HW4: индекс с датами, диапазонами и булевыми запросами

Подробная документация реализации задания:
- A) поиск по диапазону `date` + булевы формулы с датами
- B) две даты жизни (`start_date`, `end_date`) и два режима:
  - `valid` в диапазоне
  - `appeared` в диапазоне

Основа: архитектура HW2 (LSM + Roaring bitmap), с компакцией по мотивам `lsmTree`.

Реализация:
- [main.py](main.py)
- [indexer.py](indexer.py)
- [query_parser.py](query_parser.py)
- [date_utils.py](date_utils.py)
- [lsm_store.py](lsm_store.py)
- [text_processing.py](text_processing.py)
- [benchmarks.py](benchmarks.py)
- [requirements.txt](requirements.txt)

## Терминология

- **Диапазон дат** — интервал `[A, B]`, где `A` и `B` включены.
- **date** — одиночная дата события/документа.
- **start_date / end_date** — интервал жизни документа.
- **valid в диапазоне** — документ пересекается с интервалом запроса.
- **appeared в диапазоне** — `start_date` документа попадает в интервал запроса.
- **Открытый интервал** — отсутствует `end_date`, документ считается валидным «до бесконечности».
- **Токенизация** — разбиение текста на токены.
- **Стемминг** — нормализация словоформ к общему стему.
- **Roaring bitmap** — компактное множество `doc_id` с быстрыми булевыми операциями.
- **LSM compaction** — объединение дисковых сегментов с дедупликацией ключей.

## 1. Архитектура и модель данных

Индекс состоит из четырёх LSM-хранилищ и двух глобальных bitmap:

1) `term_index`
- ключ: нормализованный терм
- значение: bitmap документов

2) `date_index`
- ключ: дата `YYYYMMDD` (как строка фиксированной длины)
- значение: bitmap документов с этой датой (`date`)

3) `start_index`
- ключ: дата начала (`start_date`)
- значение: bitmap документов, начавшихся в эту дату

4) `end_index`
- ключ: дата конца (`end_date`)
- значение: bitmap документов, завершившихся в эту дату

Дополнительно:
- `all_docs.rb` — bitmap всех документов
- `open_end.rb` — документы без `end_date` (открытый интервал)

## 2. Семантика запросов по датам

Поддерживаются операнды:

- `date:[A TO B]`
  - документы, у которых поле `date` попадает в диапазон `[A, B]`

- `appeared:[A TO B]`
  - документы, у которых `start_date ∈ [A, B]`

- `valid:[A TO B]`
  - документы, чьи интервалы жизни пересекаются с `[A, B]`
  - формально: `start_date <= B` и (`end_date` отсутствует или `end_date >= A`)

Эти операнды комбинируются с термами и булевой логикой `AND`, `OR`, `NOT`.

## 3. Реализация по файлам и функциям

### [date_utils.py](date_utils.py)

Модуль утилит для дат.

Функции:
- `parse_date(value)`
  - преобразует `YYYY-MM-DD` в целое `YYYYMMDD`.
- `parse_range(expr)`
  - разбирает диапазон `A TO B`, валидирует порядок.
- `format_date_key(value)`
  - форматирует дату в строку `YYYYMMDD` для ключей LSM.
- `clamp_date(value)`
  - служебная функция (если `None`, возвращает нижнюю границу).

Константы:
- `DATE_MIN`, `DATE_MAX`

### [query_parser.py](query_parser.py)

Парсер булевых выражений с поддержкой date-операндов.

Что добавлено относительно HW2:
- токены вида:
  - `date:[...]`
  - `valid:[...]`
  - `appeared:[...]`

Функции:
- `tokenize_query()`
- `_is_operator()`
- `_is_operand()`
- `_insert_implicit_and()`
- `to_rpn()`

### [text_processing.py](text_processing.py)

Нормализация термов (как в HW2):
- стоп-слова
- стемминг RU/EN

Основные методы:
- `tokenize()`
- `normalize_term()`
- `normalize_terms()`

### [lsm_store.py](lsm_store.py)

LSM-движок хранения:
- `BloomFilter`
- `SSTable`
- `MemTableTreap`
- `LSMTree`

Компоненты компакции (заимствованы по идее из lsmTree):
- `_merge_sorted_iters()`
- `_merge_bitmap_values()`
- `compact_sstables()`

Особенность: при компакции одинаковые ключи не теряются, а их bitmap-значения объединяются (`OR`).

Важно: компакция выполняется и вручную, и автоматически во время работы при достижении порога количества SSTable.

### [indexer.py](indexer.py)

Главный класс: `DateAwareIndex`.

Структуры:
- `IndexConfig`
  - параметры индексации.

Методы:
- `__init__(config)`
  - создаёт 4 LSM-индекса и загружает глобальные bitmap.
- `_load_bitmap(path)` / `_save_bitmap(path, bm)`
  - загрузка/сохранение бинарных bitmap.
- `close()`
  - закрывает все LSM.
- `compact()`
  - запускает компакцию каждого LSM-индекса.
- `_put_bitmap(tree, key, bm)`
  - upsert с OR-слиянием bitmap.
- `add_document(...)`
  - индексация одного документа:
    - термы → `term_index`
    - `date` → `date_index`
    - `start_date` → `start_index`
    - `end_date` → `end_index`
    - без `end_date` → `open_end`
- `commit_batch(...)`
  - массовая фиксация батча во все индексы.
- `index_documents(docs, date_map, flush_every)`
  - индексация коллекции.
- `_range_union(tree, start, end)`
  - union bitmap всех ключей диапазона.
- `date_range(start, end)`
  - поиск по одному полю `date`.
- `appeared_range(start, end)`
  - поиск по `start_date`.
- `valid_in_range(start, end)`
  - пересечение интервалов жизни с диапазоном запроса.
- `term_search(term)`
  - поиск по терму.
- `query(expr)`
  - стековое выполнение RPN с `AND/OR/NOT`.
- `_eval_operand(token)`
  - интерпретация операнда:
    - терм или `date:[...]`/`valid:[...]`/`appeared:[...]`.

### [main.py](main.py)

CLI:
- `build`
  - строит индекс из директории документов
  - принимает `--dates-file`
- `query`
  - исполняет булев запрос с датами

Функции:
- `_iter_docs_from_dir()`
- `_iter_doc_paths()`
- `_load_dates(path, docs_dir)`
  - маппинг метаданных дат из JSON в `doc_id`.
- `build_index(args)`
- `query_index(args)`
- `main()`

### [benchmarks.py](benchmarks.py)

Бенчмарк сценариев:
- булевы запросы с `date:[...]`
- запросы `valid:[...]`
- запросы `appeared:[...]`

Ключевые функции:
- `_iter_docs_from_dir()`
- `_run_queries()`
- `benchmark(args)`
- `main()`

## 4. Формат запроса

Поддерживаются:
- термы (слова)
- `date:[YYYY-MM-DD TO YYYY-MM-DD]`
- `valid:[YYYY-MM-DD TO YYYY-MM-DD]`
- `appeared:[YYYY-MM-DD TO YYYY-MM-DD]`
- логические операторы `AND`, `OR`, `NOT`
- скобки

Примеры:

```text
(кот OR собака) AND date:[2024-01-01 TO 2024-12-31]
valid:[2024-01-01 TO 2024-12-31] AND лиса
appeared:[2024-03-01 TO 2024-06-30] OR птица
```

## 5. Формат файла дат

Ключ: имя файла.
Значение: объект с `date`, `start_date`, `end_date`.

```json
{
  "doc1.txt": {"date": "2024-01-10", "start_date": "2024-01-10", "end_date": null},
  "doc2.txt": {"date": "2024-03-20", "start_date": "2024-03-20", "end_date": "2024-06-01"}
}
```

## 6. Установка и запуск

Установка:

```bash
pip install -r requirements.txt
```

Построение:

```bash
python main.py build /path/to/docs /path/to/index --dates-file /path/to/dates.json --compact
```

Поиск:

```bash
python main.py query /path/to/index "valid:[2024-01-01 TO 2024-12-31] AND кот"
```

## 7. Тестовые примеры

Демо-документы:
- [demo_docs/doc1.txt](demo_docs/doc1.txt)
- [demo_docs/doc2.txt](demo_docs/doc2.txt)
- [demo_docs/doc3.txt](demo_docs/doc3.txt)
- [demo_docs/doc4.txt](demo_docs/doc4.txt)

Демо-метаданные дат:
- [demo_dates.json](demo_dates.json)

Прогон:

```bash
python main.py build demo_docs demo_index --dates-file demo_dates.json --compact
python main.py query demo_index "date:[2024-01-01 TO 2024-12-31] AND кот"
python main.py query demo_index "valid:[2024-01-01 TO 2024-12-31]"
python main.py query demo_index "appeared:[2024-01-01 TO 2024-12-31]"
```

## 8. Бенчмарк

```bash
python benchmarks.py demo_docs demo_index_bench
```

One-command demo:

```bash
./run_demo.sh
```

## 9. Практические замечания

- Старайтесь использовать единый формат даты `YYYY-MM-DD`.
- Запросы по термам проходят нормализацию (стемминг/стоп-слова).
- При `NOT` используется универсум `all_docs`.
- Документ без `end_date` считается валидным до «бесконечности».
- Автокомпакция поддерживает компактное состояние дисковых сегментов в процессе длительной индексации.
