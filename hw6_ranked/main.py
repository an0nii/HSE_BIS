from __future__ import annotations

import argparse
import os
from typing import Iterable, Tuple

from indexer import IndexConfig, RankedIndex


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


def _mk_config(args: argparse.Namespace) -> IndexConfig:
	return IndexConfig(
		index_dir=args.index_dir,
		language=args.language,
		use_stopwords=not args.no_stopwords,
		use_stemmer=not args.no_stemmer,
		champion_size=args.champion_size,
		tier1_size=args.tier1_size,
	)


def build_index(args: argparse.Namespace) -> None:
	index = RankedIndex(_mk_config(args))
	index.build(_iter_docs_from_dir(args.docs_dir))


def _print_ranked(items: list[tuple[int, float]]) -> None:
	if not items:
		print("[]")
		return
	for doc_id, score in items:
		print(f"{doc_id}\t{score:.6f}")


def query_tfidf(args: argparse.Namespace) -> None:
	index = RankedIndex(_mk_config(args))
	_print_ranked(index.rank_tfidf(args.query, k=args.k))


def query_vector(args: argparse.Namespace) -> None:
	index = RankedIndex(_mk_config(args))
	_print_ranked(index.rank_vector_space(args.query, k=args.k))


def query_topk(args: argparse.Namespace) -> None:
	index = RankedIndex(_mk_config(args))
	_print_ranked(index.rank_inexact_topk(args.query, k=args.k))


def main() -> None:
	parser = argparse.ArgumentParser(description="HW6: Ranked retrieval (TF-IDF / VSM / Inexact top-K)")
	sub = parser.add_subparsers(dest="cmd", required=True)

	p_build = sub.add_parser("build", help="Построить ранжированный индекс")
	p_build.add_argument("docs_dir", help="Директория с документами")
	p_build.add_argument("index_dir", help="Директория индекса")
	p_build.add_argument("--language", default="ru+en")
	p_build.add_argument("--no-stopwords", action="store_true")
	p_build.add_argument("--no-stemmer", action="store_true")
	p_build.add_argument("--champion-size", type=int, default=16)
	p_build.add_argument("--tier1-size", type=int, default=24)
	p_build.set_defaults(func=build_index)

	for name, help_text, fn in (
		("tfidf", "Ранжирование по TF-IDF", query_tfidf),
		("vsm", "Векторная модель (cosine)", query_vector),
		("topk", "Inexact top-K (champion+tiered)", query_topk),
	):
		p = sub.add_parser(name, help=help_text)
		p.add_argument("index_dir", help="Директория индекса")
		p.add_argument("query", help="Текст запроса")
		p.add_argument("-k", type=int, default=5)
		p.add_argument("--language", default="ru+en")
		p.add_argument("--no-stopwords", action="store_true")
		p.add_argument("--no-stemmer", action="store_true")
		p.add_argument("--champion-size", type=int, default=16)
		p.add_argument("--tier1-size", type=int, default=24)
		p.set_defaults(func=fn)

	args = parser.parse_args()
	args.func(args)


if __name__ == "__main__":
	main()
