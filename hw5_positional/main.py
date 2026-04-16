from __future__ import annotations

import argparse
import os
from typing import Iterable, Tuple

from indexer import IndexConfig, PositionalIndexLSM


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
	index = PositionalIndexLSM(config)
	index.index_documents(_iter_docs_from_dir(args.docs_dir), flush_every=args.flush_every)
	if args.compact:
		index.compact()
	index.close()


def phrase_query(args: argparse.Namespace) -> None:
	config = IndexConfig(
		index_dir=args.index_dir,
		memtable_max=args.memtable_max,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
	)
	index = PositionalIndexLSM(config)
	results = index.phrase_query(args.phrase)
	index.close()
	if not results:
		print("[]")
		return
	print("\n".join(map(str, results)))


def main() -> None:
	parser = argparse.ArgumentParser(description="Позиционный индекс и фразовый поиск")
	sub = parser.add_subparsers(dest="cmd", required=True)

	p_build = sub.add_parser("build", help="Построить позиционный индекс")
	p_build.add_argument("docs_dir", help="Директория с документами")
	p_build.add_argument("index_dir", help="Директория индекса")
	p_build.add_argument("--memtable-max", type=int, default=1000)
	p_build.add_argument("--flush-every", type=int, default=1000)
	p_build.add_argument("--language", default="ru+en")
	p_build.add_argument("--no-stopwords", action="store_true")
	p_build.add_argument("--no-stemmer", action="store_true")
	p_build.add_argument("--compact", action="store_true")
	p_build.set_defaults(func=build_index)

	p_phrase = sub.add_parser("phrase", help="Фразовый поиск без пост-фильтрации")
	p_phrase.add_argument("index_dir", help="Директория индекса")
	p_phrase.add_argument("phrase", help="Фраза для поиска")
	p_phrase.add_argument("--memtable-max", type=int, default=1000)
	p_phrase.add_argument("--language", default="ru+en")
	p_phrase.add_argument("--no-stopwords", action="store_true")
	p_phrase.add_argument("--no-stemmer", action="store_true")
	p_phrase.set_defaults(func=phrase_query)

	args = parser.parse_args()
	args.func(args)


if __name__ == "__main__":
	main()
