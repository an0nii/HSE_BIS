from __future__ import annotations

import argparse
import os
import shutil
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from pyroaring import BitMap

from indexer import IndexConfig, InvertedIndexLSM
from query_parser import to_rpn
from text_processing import TextProcessor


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


@dataclass
class InMemoryIndex:
	index: Dict[str, BitMap]
	all_docs: BitMap
	processor: TextProcessor

	def get_docs_for_term(self, term: str) -> BitMap:
		term_norm = self.processor.normalize_term(term)
		if not term_norm:
			return BitMap()
		return self.index.get(term_norm, BitMap())

	def query(self, expr: str) -> List[int]:
		rpn = to_rpn(expr)
		stack: List[BitMap] = []
		for token in rpn:
			up = token.upper()
			if up == "NOT":
				if not stack:
					raise ValueError("Недостаточно операндов для NOT")
				a = stack.pop()
				stack.append(self.all_docs - a)
			elif up == "AND":
				if len(stack) < 2:
					raise ValueError("Недостаточно операндов для AND")
				b = stack.pop()
				a = stack.pop()
				stack.append(a & b)
			elif up == "OR":
				if len(stack) < 2:
					raise ValueError("Недостаточно операндов для OR")
				b = stack.pop()
				a = stack.pop()
				stack.append(a | b)
			else:
				stack.append(self.get_docs_for_term(token))
		if len(stack) != 1:
			raise ValueError("Некорректная булева формула")
		return list(stack[0])


@dataclass
class BenchmarkResult:
	name: str
	build_seconds: float
	query_seconds: float
	queries_count: int
	avg_query_ms: float


def _build_in_memory(docs: Iterable[Tuple[int, str]], processor: TextProcessor) -> InMemoryIndex:
	index: Dict[str, BitMap] = {}
	all_docs = BitMap()
	for doc_id, text in docs:
		terms = processor.tokenize(text)
		for term in terms:
			bm = index.get(term)
			if bm is None:
				bm = BitMap()
				index[term] = bm
			bm.add(doc_id)
		all_docs.add(doc_id)
	return InMemoryIndex(index=index, all_docs=all_docs, processor=processor)


def _run_queries(fn, queries: List[str]) -> float:
	start = time.perf_counter()
	for q in queries:
		fn(q)
	end = time.perf_counter()
	return end - start


def _load_queries(args: argparse.Namespace) -> List[str]:
	if args.queries_file:
		with open(args.queries_file, "r", encoding="utf-8") as f:
			return [line.strip() for line in f if line.strip()]
	if args.queries:
		return [q.strip() for q in args.queries.split(";") if q.strip()]
	return ["данные AND база", "(кот OR собака) AND NOT птица", "machine AND learning"]


def benchmark_a(docs: List[Tuple[int, str]], queries: List[str]) -> BenchmarkResult:
	processor = TextProcessor(use_stopwords=False, use_stemmer=False, language="ru+en")
	start = time.perf_counter()
	index = _build_in_memory(docs, processor)
	build_seconds = time.perf_counter() - start
	query_seconds = _run_queries(index.query, queries)
	return BenchmarkResult(
		name="A: память, без нормализации",
		build_seconds=build_seconds,
		query_seconds=query_seconds,
		queries_count=len(queries),
		avg_query_ms=(query_seconds / max(1, len(queries))) * 1000,
	)


def benchmark_b(docs: List[Tuple[int, str]], queries: List[str]) -> BenchmarkResult:
	processor = TextProcessor(use_stopwords=True, use_stemmer=True, language="ru+en")
	start = time.perf_counter()
	index = _build_in_memory(docs, processor)
	build_seconds = time.perf_counter() - start
	query_seconds = _run_queries(index.query, queries)
	return BenchmarkResult(
		name="B: память, стоп-слова + стемминг",
		build_seconds=build_seconds,
		query_seconds=query_seconds,
		queries_count=len(queries),
		avg_query_ms=(query_seconds / max(1, len(queries))) * 1000,
	)


def benchmark_d(docs: List[Tuple[int, str]], queries: List[str], index_dir: str, memtable_max: int) -> BenchmarkResult:
	if os.path.exists(index_dir):
		shutil.rmtree(index_dir)
	os.makedirs(index_dir, exist_ok=True)

	config = IndexConfig(
		index_dir=index_dir,
		memtable_max=memtable_max,
		language="ru+en",
		use_stopwords=True,
		use_stemmer=True,
	)
	index = InvertedIndexLSM(config)
	start = time.perf_counter()
	index.index_documents(docs)
	build_seconds = time.perf_counter() - start
	query_seconds = _run_queries(index.query, queries)
	index.close()
	return BenchmarkResult(
		name="D: LSM + Roaring",
		build_seconds=build_seconds,
		query_seconds=query_seconds,
		queries_count=len(queries),
		avg_query_ms=(query_seconds / max(1, len(queries))) * 1000,
	)


def _print_result(res: BenchmarkResult) -> None:
	print(f"{res.name}")
	print(f"  build: {res.build_seconds:.4f}s")
	print(f"  queries: {res.query_seconds:.4f}s total")
	print(f"  avg query: {res.avg_query_ms:.3f}ms ({res.queries_count} queries)")


def main() -> None:
	parser = argparse.ArgumentParser(description="Бенчмарки для пунктов A, B, D")
	parser.add_argument("docs_dir", help="Директория с текстовыми файлами")
	parser.add_argument("index_dir", help="Директория для LSM индекса")
	parser.add_argument("--queries", help="Список запросов через ';'")
	parser.add_argument("--queries-file", help="Файл со списком запросов, по одному в строке")
	parser.add_argument("--memtable-max", type=int, default=1000)
	args = parser.parse_args()
	if not os.path.isdir(args.docs_dir):
		print("docs: 0 | queries: 0")
		print("Путь к документам не найден. Укажите существующую директорию с текстовыми файлами.")
		return

	docs = list(_iter_docs_from_dir(args.docs_dir))
	queries = _load_queries(args)

	print(f"docs: {len(docs)} | queries: {len(queries)}")
	if not docs:
		print("Нет документов для индексации. Бенчмарки пропущены.")
		return

	res_a = benchmark_a(docs, queries)
	res_b = benchmark_b(docs, queries)
	res_d = benchmark_d(docs, queries, args.index_dir, args.memtable_max)

	_print_result(res_a)
	_print_result(res_b)
	_print_result(res_d)


if __name__ == "__main__":
	main()
