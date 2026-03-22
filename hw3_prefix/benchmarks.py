from __future__ import annotations

import argparse
import os
import shutil
import time
from typing import Iterable, List, Tuple

from indexer import IndexConfig, PrefixWildcardIndex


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
		k=args.k,
	)
	index = PrefixWildcardIndex(config)

	start = time.perf_counter()
	index.index_documents(docs, flush_every=args.flush_every)
	build_seconds = time.perf_counter() - start

	prefix_seconds = _run_queries(index.prefix_search, args.prefix_queries)
	wildcard_seconds = _run_queries(index.wildcard_search, args.wildcard_queries)

	index.close()

	print(f"docs: {len(docs)}")
	print(f"build: {build_seconds:.4f}s")
	print(f"prefix: {prefix_seconds:.4f}s total ({len(args.prefix_queries)} queries)")
	print(f"wildcard: {wildcard_seconds:.4f}s total ({len(args.wildcard_queries)} queries)")


def main() -> None:
	parser = argparse.ArgumentParser(description="Бенчмарк prefix/wildcard поиска")
	parser.add_argument("docs_dir", help="Директория с текстовыми файлами")
	parser.add_argument("index_dir", help="Директория для индекса")
	parser.add_argument("--memtable-max", type=int, default=1000)
	parser.add_argument("--flush-every", type=int, default=1000)
	parser.add_argument("--language", default="ru+en")
	parser.add_argument("--no-stopwords", action="store_true")
	parser.add_argument("--no-stemmer", action="store_true")
	parser.add_argument("--k", type=int, default=3)
	parser.add_argument(
		"--prefix-queries",
		nargs="*",
		default=["ко", "со", "дер"],
		help="Список префиксов",
	)
	parser.add_argument(
		"--wildcard-queries",
		nargs="*",
		default=["*дерев*", "ко*", "*лис*"],
		help="Список wildcard запросов",
	)
	args = parser.parse_args()
	benchmark(args)


if __name__ == "__main__":
	main()
