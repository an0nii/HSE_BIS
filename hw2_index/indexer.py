from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from pyroaring import BitMap

from lsm_store import LSMTree, bitmap_from_str, bitmap_to_str
from query_parser import to_rpn
from text_processing import TextProcessor


@dataclass
class IndexConfig:
	index_dir: str
	memtable_max: int = 1000
	language: str = "ru+en"
	use_stopwords: bool = True
	use_stemmer: bool = True


class InvertedIndexLSM:
	def __init__(self, config: IndexConfig):
		self.config = config
		self._processor = TextProcessor(
			language=config.language,
			use_stopwords=config.use_stopwords,
			use_stemmer=config.use_stemmer,
		)
		self._lsm = LSMTree(os.path.join(config.index_dir, "lsm_data"), memtable_max=config.memtable_max)
		self._meta_path = os.path.join(config.index_dir, "metadata.json")
		self._all_docs_path = os.path.join(config.index_dir, "all_docs.rb")
		self._all_docs = self._load_all_docs()

	def _load_all_docs(self) -> BitMap:
		if not os.path.exists(self._all_docs_path):
			return BitMap()
		with open(self._all_docs_path, "rb") as f:
			data = f.read()
			return BitMap.deserialize(data)

	def _save_all_docs(self) -> None:
		with open(self._all_docs_path, "wb") as f:
			f.write(self._all_docs.serialize())

	def _save_metadata(self) -> None:
		meta = {
			"total_docs": len(self._all_docs),
			"language": self.config.language,
			"use_stopwords": self.config.use_stopwords,
			"use_stemmer": self.config.use_stemmer,
		}
		with open(self._meta_path, "w", encoding="utf-8") as f:
			json.dump(meta, f, ensure_ascii=False, indent=2)

	def close(self) -> None:
		self._lsm.close()

	def compact(self) -> None:
		self._lsm.compact()

	def add_document(self, doc_id: int, text: str, batch: Optional[Dict[str, BitMap]] = None) -> Dict[str, BitMap]:
		terms = self._processor.tokenize(text)
		if batch is None:
			batch = {}
		for term in terms:
			bm = batch.get(term)
			if bm is None:
				bm = BitMap()
				batch[term] = bm
			bm.add(doc_id)
		self._all_docs.add(doc_id)
		return batch

	def commit_batch(self, batch: Dict[str, BitMap]) -> None:
		for term, bm in batch.items():
			current = self._lsm.get(term)
			if current:
				old_bm = BitMap.deserialize(bitmap_from_str(current))
				bm |= old_bm
			self._lsm.put(term, bitmap_to_str(bm.serialize()))
		self._save_all_docs()
		self._save_metadata()

	def index_documents(self, docs: Iterable[tuple[int, str]], flush_every: int = 1000) -> None:
		batch: Dict[str, BitMap] = {}
		count = 0
		for doc_id, text in docs:
			self.add_document(doc_id, text, batch=batch)
			count += 1
			if count % flush_every == 0:
				self.commit_batch(batch)
				batch = {}
		if batch:
			self.commit_batch(batch)

	def get_docs_for_term(self, term: str) -> BitMap:
		term_norm = self._processor.normalize_term(term)
		if not term_norm:
			return BitMap()
		value = self._lsm.get(term_norm)
		if not value:
			return BitMap()
		return BitMap.deserialize(bitmap_from_str(value))

	def query(self, expr: str) -> List[int]:
		rpn = to_rpn(expr)
		stack: List[BitMap] = []
		for token in rpn:
			up = token.upper()
			if up == "NOT":
				if not stack:
					raise ValueError("Недостаточно операндов для NOT")
				a = stack.pop()
				stack.append(self._all_docs - a)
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
