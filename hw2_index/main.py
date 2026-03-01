from __future__ import annotations

import argparse
import os
from typing import Iterable, Tuple

from indexer import IndexConfig, InvertedIndexLSM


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


def build_index(args: argparse.Namespace) -> None:
	config = IndexConfig(
		index_dir=args.index_dir,
		memtable_max=args.memtable_max,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
	)
	index = InvertedIndexLSM(config)
	index.index_documents(_iter_docs_from_dir(args.docs_dir), flush_every=args.flush_every)
	if args.compact:
		index.compact()
	index.close()


def query_index(args: argparse.Namespace) -> None:
	config = IndexConfig(
		index_dir=args.index_dir,
		memtable_max=args.memtable_max,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
	)
	index = InvertedIndexLSM(config)
	results = index.query(args.query)
	index.close()
	print("\n".join(map(str, results)))


def main() -> None:
	parser = argparse.ArgumentParser(description="LSM-инвертированный индекс на Roaring Bitmaps")
	sub = parser.add_subparsers(dest="cmd", required=True)

	p_build = sub.add_parser("build", help="Построить индекс из директории")
	p_build.add_argument("docs_dir", help="Директория с текстовыми файлами")
	p_build.add_argument("index_dir", help="Директория для индекса")
	p_build.add_argument("--memtable-max", type=int, default=1000)
	p_build.add_argument("--flush-every", type=int, default=1000)
	p_build.add_argument("--language", default="ru+en")
	p_build.add_argument("--no-stopwords", action="store_true")
	p_build.add_argument("--no-stemmer", action="store_true")
	p_build.add_argument("--compact", action="store_true")
	p_build.set_defaults(func=build_index)

	p_query = sub.add_parser("query", help="Запрос по булевой формуле")
	p_query.add_argument("index_dir", help="Директория индекса")
	p_query.add_argument("query", help='Пример: "(кот OR собака) AND NOT птица"')
	p_query.add_argument("--memtable-max", type=int, default=1000)
	p_query.add_argument("--language", default="ru+en")
	p_query.add_argument("--no-stopwords", action="store_true")
	p_query.add_argument("--no-stemmer", action="store_true")
	p_query.set_defaults(func=query_index)

	args = parser.parse_args()
	args.func(args)


if __name__ == "__main__":
	main()
