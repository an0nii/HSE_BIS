from __future__ import annotations

import argparse
import os
import shutil
import time
from typing import Dict, Iterable, List, Optional, Tuple

from date_utils import parse_date
from indexer import DateAwareIndex, IndexConfig


def _iter_docs_from_dir(path: str) -> Iterable[Tuple[int, str]]:
	doc_id = 0
	for root, _, files in os.walk(path):
		for name in sorted(files):
			full = os.path.join(root, name)
			if not os.path.isfile(full):
				continue
			try:
				with open(full, "r", encoding="utf-8") as f:
					yield doc_id, f.read()
			except UnicodeDecodeError:
				with open(full, "r", encoding="latin-1") as f:
					yield doc_id, f.read()
			doc_id += 1


def _run_queries(fn, queries: List[str]) -> float:
	start = time.perf_counter()
	for q in queries:
		fn(q)
	end = time.perf_counter()
	return end - start


def benchmark(args: argparse.Namespace) -> None:
	if not os.path.isdir(args.docs_dir):
		print("docs: 0 | queries: 0")
		print("Путь к документам не найден. Укажите существующую директорию с текстовыми файлами.")
		return

	docs = list(_iter_docs_from_dir(args.docs_dir))
	if not docs:
		print("Нет документов для индексации. Бенчмарк пропущен.")
		return

	if os.path.exists(args.index_dir):
		shutil.rmtree(args.index_dir)
	os.makedirs(args.index_dir, exist_ok=True)

	config = IndexConfig(
		index_dir=args.index_dir,
		memtable_max=args.memtable_max,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
	)
	index = DateAwareIndex(config)

	start = time.perf_counter()
	index.index_documents(docs, date_map=args.date_map, flush_every=args.flush_every)
	build_seconds = time.perf_counter() - start

	bool_seconds = _run_queries(index.query, args.bool_queries)
	valid_seconds = _run_queries(index.query, args.valid_queries)
	appeared_seconds = _run_queries(index.query, args.appeared_queries)

	index.close()

	print(f"docs: {len(docs)}")
	print(f"build: {build_seconds:.4f}s")
	print(f"bool: {bool_seconds:.4f}s total ({len(args.bool_queries)} queries)")
	print(f"valid: {valid_seconds:.4f}s total ({len(args.valid_queries)} queries)")
	print(f"appeared: {appeared_seconds:.4f}s total ({len(args.appeared_queries)} queries)")


def main() -> None:
	parser = argparse.ArgumentParser(description="Бенчмарк поиска по датам")
	parser.add_argument("docs_dir", help="Директория с текстовыми файлами")
	parser.add_argument("index_dir", help="Директория для индекса")
	parser.add_argument("--memtable-max", type=int, default=1000)
	parser.add_argument("--flush-every", type=int, default=1000)
	parser.add_argument("--language", default="ru+en")
	parser.add_argument("--no-stopwords", action="store_true")
	parser.add_argument("--no-stemmer", action="store_true")
	parser.add_argument(
		"--bool-queries",
		nargs="*",
		default=[
			"кот AND date:[2024-01-01 TO 2024-12-31]",
			"(собака OR лиса) AND date:[2023-01-01 TO 2025-12-31]",
		],
	)
	parser.add_argument(
		"--valid-queries",
		nargs="*",
		default=[
			"valid:[2024-01-01 TO 2024-12-31]",
		],
	)
	parser.add_argument(
		"--appeared-queries",
		nargs="*",
		default=[
			"appeared:[2024-01-01 TO 2024-12-31]",
		],
	)
	args = parser.parse_args()

	args.date_map = {
		0: {"date": "2024-01-10", "start_date": "2024-01-10", "end_date": None},
		1: {"date": "2024-03-20", "start_date": "2024-03-20", "end_date": "2024-06-01"},
		2: {"date": "2023-11-05", "start_date": "2023-11-05", "end_date": None},
		3: {"date": "2024-05-15", "start_date": "2024-05-15", "end_date": "2024-12-31"},
	}

	benchmark(args)


if __name__ == "__main__":
	main()
