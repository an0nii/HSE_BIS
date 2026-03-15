from __future__ import annotations

import argparse
import json
import os
from typing import Dict, Iterable, Optional, Tuple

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


def _load_dates(path: Optional[str], docs_dir: str) -> Dict[int, Dict[str, Optional[str]]]:
	if not path:
		return {}
	with open(path, "r", encoding="utf-8") as f:
		data = json.load(f)

	name_to_id = {}
	for i, (_, name) in enumerate(sorted((p, os.path.basename(p)) for p in _iter_doc_paths(docs_dir))):
		name_to_id[name] = i

	result: Dict[int, Dict[str, Optional[str]]] = {}
	for name, meta in data.items():
		if name not in name_to_id:
			continue
		doc_id = name_to_id[name]
		result[doc_id] = {
			"date": meta.get("date"),
			"start_date": meta.get("start_date"),
			"end_date": meta.get("end_date"),
		}
	return result


def _iter_doc_paths(path: str) -> Iterable[str]:
	for root, _, files in os.walk(path):
		for name in sorted(files):
			full = os.path.join(root, name)
			if os.path.isfile(full):
				yield full


def build_index(args: argparse.Namespace) -> None:
	config = IndexConfig(
		index_dir=args.index_dir,
		memtable_max=args.memtable_max,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
	)
	index = DateAwareIndex(config)
	date_map = _load_dates(args.dates_file, args.docs_dir)
	index.index_documents(_iter_docs_from_dir(args.docs_dir), date_map=date_map, flush_every=args.flush_every)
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
	index = DateAwareIndex(config)
	results = index.query(args.query)
	index.close()
	print("\n".join(map(str, results)))


def main() -> None:
	parser = argparse.ArgumentParser(description="Поиск по датам и булевым формулам")
	sub = parser.add_subparsers(dest="cmd", required=True)

	p_build = sub.add_parser("build", help="Построить индекс из директории")
	p_build.add_argument("docs_dir", help="Директория с текстовыми файлами")
	p_build.add_argument("index_dir", help="Директория для индекса")
	p_build.add_argument("--dates-file", help="JSON с датами по именам файлов")
	p_build.add_argument("--memtable-max", type=int, default=1000)
	p_build.add_argument("--flush-every", type=int, default=1000)
	p_build.add_argument("--language", default="ru+en")
	p_build.add_argument("--no-stopwords", action="store_true")
	p_build.add_argument("--no-stemmer", action="store_true")
	p_build.add_argument("--compact", action="store_true")
	p_build.set_defaults(func=build_index)

	p_query = sub.add_parser("query", help="Запрос по булевой формуле")
	p_query.add_argument("index_dir", help="Директория индекса")
	p_query.add_argument(
		"query",
		help='Пример: "(кот OR собака) AND date:[2024-01-01 TO 2024-12-31]"',
	)
	p_query.add_argument("--memtable-max", type=int, default=1000)
	p_query.add_argument("--language", default="ru+en")
	p_query.add_argument("--no-stopwords", action="store_true")
	p_query.add_argument("--no-stemmer", action="store_true")
	p_query.set_defaults(func=query_index)

	args = parser.parse_args()
	args.func(args)


if __name__ == "__main__":
	main()
