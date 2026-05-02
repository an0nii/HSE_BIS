from __future__ import annotations

import argparse
import os
import shutil
import time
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


def benchmark(args: argparse.Namespace) -> None:
	if os.path.exists(args.index_dir):
		shutil.rmtree(args.index_dir)

	index = RankedIndex(
		IndexConfig(
			index_dir=args.index_dir,
			language=args.language,
			use_stopwords=not args.no_stopwords,
			use_stemmer=not args.no_stemmer,
			champion_size=args.champion_size,
			tier1_size=args.tier1_size,
		)
	)
	docs = list(_iter_docs_from_dir(args.docs_dir))
	if not docs:
		print("docs: 0")
		return

	start = time.perf_counter()
	index.build(docs)
	build_t = time.perf_counter() - start

	queries = args.queries or [
		"космический корабль",
		"ранжированный поиск",
		"champion lists tiered index",
	]

	def _run(fn):
		t0 = time.perf_counter()
		for q in queries:
			fn(q, k=args.k)
		return time.perf_counter() - t0

	tfidf_t = _run(index.rank_tfidf)
	vsm_t = _run(index.rank_vector_space)
	topk_t = _run(index.rank_inexact_topk)

	print(f"docs: {len(docs)}")
	print(f"build: {build_t:.4f}s")
	print(f"tfidf: {tfidf_t:.4f}s total ({len(queries)} queries)")
	print(f"vsm: {vsm_t:.4f}s total ({len(queries)} queries)")
	print(f"topk(inexact): {topk_t:.4f}s total ({len(queries)} queries)")


def main() -> None:
	parser = argparse.ArgumentParser(description="HW6 benchmark")
	parser.add_argument("docs_dir")
	parser.add_argument("index_dir")
	parser.add_argument("--language", default="ru+en")
	parser.add_argument("--no-stopwords", action="store_true")
	parser.add_argument("--no-stemmer", action="store_true")
	parser.add_argument("--champion-size", type=int, default=16)
	parser.add_argument("--tier1-size", type=int, default=24)
	parser.add_argument("--queries", nargs="*")
	parser.add_argument("-k", type=int, default=5)
	args = parser.parse_args()
	benchmark(args)


if __name__ == "__main__":
	main()
