# HW3: префиксный и wildcard-поиск (k-gram)

Подробная документация реализации задания:
- A) поиск по префиксу
- B) поиск по wildcard через k-gram индекс

Реализация:
- [main.py](main.py)
- [indexer.py](indexer.py)
- [lsm_store.py](lsm_store.py)
- [text_processing.py](text_processing.py)
- [benchmarks.py](benchmarks.py)
- [requirements.txt](requirements.txt)

## Терминология

- **Префиксный поиск** — поиск слов, начинающихся с заданной строки (`маш*`).
- **Wildcard-поиск** — поиск по шаблону с подстановкой `*` (например, `*дерев*`, `ко*`, `*лог`).
- **k-gram** — подстрока длины `k`. Для терма строится множество k-грамм, используемое как быстрый фильтр кандидатов.
- **Фильтрация кандидатов** — сначала узкий кандидатный набор по k-граммам, потом точная проверка regex.
- **Токенизация** — выделение слов из текста.
- **Стемминг** — приведение словоформ к общему стему (корню в эвристическом смысле).
- **Обратный индекс** — `терм -> документы`.
- **LSM + SSTable** — write-optimized хранение с периодическим объединением сегментов.

## 1. Идея и архитектура

Проект строится поверх подхода HW2 (LSM + Roaring bitmap), но добавляет второй индекс — k-gram.

Используются два LSM-хранилища:

1) **term_index**
- ключ: нормализованный терм
- значение: bitmap документов, где терм встречается

2) **kgram_index**
- ключ: `KG:<gram>`
- значение: bitmap id термов, которые содержат эту k-грамму

Также хранится [terms.json](terms.json) (в каталоге индекса):
- массив термов,
- индекс в массиве = `term_id`.

## 2. Зачем нужен k-gram для wildcard

Wildcard-шаблон вроде `*дерев*` может совпадать с большим количеством слов.
Полный перебор всех термов медленный.

Оптимизация:
- выделяем k-граммы из шаблона,
- берём по ним кандидатов из `kgram_index`,
- пересекаем кандидатов,
- только потом финально проверяем regex.

Это стандартный приём в полнотекстовом поиске для ускорения wildcard-запросов.

## 3. Реализация по файлам и функциям

### [text_processing.py](text_processing.py)

Класс `TextProcessor` полностью аналогичен HW2:
- токенизация,
- удаление стоп-слов,
- стемминг RU/EN,
- нормализация термов для индекса и запросов.

Ключевые методы:
- `__post_init__()`
- `_load_stopwords()`
- `_load_stemmer()`
- `_stem()`
- `tokenize()`
- `normalize_term()`
- `normalize_terms()`

### [lsm_store.py](lsm_store.py)

LSM-движок из HW2:
- `BloomFilter`, `SSTable`, `MemTableTreap`, `LSMTree`
- range scan для префиксного поиска
- compaction с merge bitmap-значений по одинаковому ключу

Ключевые функции компакции:
- `_merge_sorted_iters()`
- `_merge_bitmap_values()`
- `compact_sstables()`

Важно: компакция работает не только по явному вызову, но и автоматически во время работы индекса при достижении порога числа SSTable.

### [indexer.py](indexer.py)

Главный класс `PrefixWildcardIndex`.

Структуры:
- `IndexConfig`
	- параметры индекса: `index_dir`, `memtable_max`, языковые настройки, `k`.

Поля `PrefixWildcardIndex`:
- `_term_index`: LSM для `term -> docs bitmap`
- `_kgram_index`: LSM для `kgram -> term_id bitmap`
- `_term_list` и `_term_to_id`: словарь терминов и их id
- `_terms_path`: путь к `terms.json`

Методы:
- `__init__(config)`
	- инициализирует все индексы и загружает `terms.json`.
- `_load_terms()` / `_save_terms()`
	- загрузка/сохранение словаря терминов.
- `_get_or_add_term_id(term)`
	- выдаёт стабильный `term_id`.
- `_term_bitmap_get(key)`
	- читает bitmap документов по терму.
- `_kgram_bitmap_get(key)`
	- читает bitmap term_id по k-грамме.
- `_kgrams(term, k)`
	- строит k-граммы терма с якорями `$...$`.
- `_pattern_kgrams(pattern, k)`
	- извлекает k-граммы из wildcard-шаблона.
- `_normalize_pattern(pattern)`
	- нормализация wildcard-шаблона (с учётом `*`).
- `add_document(...)`
	- добавляет документ в оба индекса:
		- в `term_index` по термам,
		- в `kgram_index` по k-граммам термов.
- `commit_batch(term_batch, kgram_batch)`
	- фиксирует батчи в LSM с OR-слиянием bitmap.
- `index_documents(docs, flush_every)`
	- массовая индексация.
- `prefix_search(prefix)`
	- префиксный поиск через диапазонный scan в `term_index`.
- `wildcard_search(pattern)`
	- wildcard через k-gram:
		- кандидаты по k-граммам,
		- пересечение,
		- regex-фильтр,
		- объединение `doc_id` bitmap.

### [main.py](main.py)

CLI с командами:
- `build` — построение индекса
- `prefix` — поиск по префиксу
- `wildcard` — поиск по wildcard

Функции:
- `_iter_docs_from_dir()`
	- итерация документов с назначением `doc_id`.
- `build_index(args)`
	- сборка индекса.
- `prefix_query(args)`
	- выполнение префиксного запроса.
- `wildcard_query(args)`
	- выполнение wildcard-запроса.

### [benchmarks.py](benchmarks.py)

Замеряет:
- время построения индекса
- суммарное время набора префиксных запросов
- суммарное время набора wildcard-запросов

Ключевые функции:
- `_iter_docs_from_dir()`
- `_run_queries()`
- `benchmark(args)`
- `main()`

## 4. Как работает префиксный поиск

Пусть запрос `ко`.

1. Нормализуем префикс.
2. Делаем диапазон в лексикографическом порядке:
	 - `start = "ко"`
	 - `end = "ко\uffff"`
3. Вызываем `range_scan` по `term_index`.
4. Для всех термов диапазона объединяем их `doc_id` bitmap.
5. Возвращаем список документов.

Важно: префикс ищет **начало слова**, не подстроку в середине.

## 5. Как работает wildcard-поиск

Пусть шаблон `*дерев*`.

1. Нормализуем шаблон.
2. Извлекаем k-граммы из фрагментов между `*`.
3. Для каждой k-граммы берём кандидатов term_id.
4. Пересекаем bitmap кандидатов.
5. Строим regex из шаблона и фильтруем оставшиеся термы.
6. Суммируем `doc_id` bitmap подходящих термов.

## 6. Формат хранения индекса

В каталоге индекса:
- `term_index/` — LSM-таблицы `term -> docs bitmap`
- `kgram_index/` — LSM-таблицы `kgram -> term_id bitmap`
- `terms.json` — словарь терминов

## 7. Установка и запуск

Установка:

```bash
pip install -r requirements.txt
```

Построение:

```bash
python main.py build /path/to/docs /path/to/index --compact
```

Префикс:

```bash
python main.py prefix /path/to/index "маш"
```

Wildcard:

```bash
python main.py wildcard /path/to/index "*дерев*"
```

## 8. Тестовые примеры

Демо-файлы:
- [demo_docs/doc1.txt](demo_docs/doc1.txt)
- [demo_docs/doc2.txt](demo_docs/doc2.txt)
- [demo_docs/doc3.txt](demo_docs/doc3.txt)
- [demo_docs/doc4.txt](demo_docs/doc4.txt)

Прогон:

```bash
python main.py build demo_docs demo_index --compact
python main.py prefix demo_index "ко"
python main.py wildcard demo_index "*дерев*"
```

## 9. Бенчмарк

```bash
python benchmarks.py demo_docs demo_index_bench
```

One-command demo:

```bash
./run_demo.sh
```

## 10. Практические замечания

- Префикс и wildcard применяются к **нормализованным** термам.
- Если нужен поиск по исходной форме без стемминга — запускайте с `--no-stemmer`.
- Параметр `--k` влияет на компромисс скорость/память wildcard-поиска.
- Автокомпакция поддерживает контролируемое число SSTable и уменьшает деградацию чтений на длительных сессиях индексации.
