from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from lsm_store import LSMTree
from text_processing import TextProcessor


Posting = Dict[int, List[int]]
Batch = Dict[str, Posting]


@dataclass
class IndexConfig:
	index_dir: str
	memtable_max: int = 1000
	language: str = "ru+en"
	use_stopwords: bool = True
	use_stemmer: bool = True


class PositionalIndexLSM:
	def __init__(self, config: IndexConfig):
		self.config = config
		self._processor = TextProcessor(
			language=config.language,
			use_stopwords=config.use_stopwords,
			use_stemmer=config.use_stemmer,
		)
		self._lsm = LSMTree(
			os.path.join(config.index_dir, "lsm_data"),
			memtable_max=config.memtable_max,
			merge_values=self._merge_postings_values,
		)
		self._meta_path = os.path.join(config.index_dir, "metadata.json")
		self._all_docs_path = os.path.join(config.index_dir, "all_docs.json")
		self._all_docs = self._load_all_docs()

	def _load_all_docs(self) -> List[int]:
		if not os.path.exists(self._all_docs_path):
			return []
		with open(self._all_docs_path, "r", encoding="utf-8") as f:
			return json.load(f)

	def _save_all_docs(self) -> None:
		with open(self._all_docs_path, "w", encoding="utf-8") as f:
			json.dump(sorted(set(self._all_docs)), f, ensure_ascii=False, indent=2)

	def _save_metadata(self) -> None:
		meta = {
			"total_docs": len(set(self._all_docs)),
			"language": self.config.language,
			"use_stopwords": self.config.use_stopwords,
			"use_stemmer": self.config.use_stemmer,
			"index_type": "positional",
		}
		with open(self._meta_path, "w", encoding="utf-8") as f:
			json.dump(meta, f, ensure_ascii=False, indent=2)

	def close(self) -> None:
		self._lsm.close()

	def compact(self) -> None:
		self._lsm.compact()

	@staticmethod
	def _decode_postings(raw: str) -> Posting:
		if not raw:
			return {}
		obj = json.loads(raw)
		return {int(doc_id): positions for doc_id, positions in obj.items()}

	@staticmethod
	def _encode_postings(postings: Posting) -> str:
		normalized = {str(k): sorted(set(v)) for k, v in postings.items()}
		return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))

	def _merge_postings(self, current: Optional[str], incoming: Posting) -> Posting:
		merged = dict(incoming)
		if current:
			existing = self._decode_postings(current)
			for doc_id, positions in existing.items():
				if doc_id in merged:
					merged[doc_id] = sorted(set(merged[doc_id]) | set(positions))
				else:
					merged[doc_id] = positions
		return merged

	@staticmethod
	def _merge_postings_values(_key: str, values: List[str]) -> str:
		merged: Posting = {}
		for raw in values:
			obj = json.loads(raw)
			for doc_id_s, positions in obj.items():
				doc_id = int(doc_id_s)
				if doc_id not in merged:
					merged[doc_id] = list(positions)
				else:
					merged[doc_id] = sorted(set(merged[doc_id]) | set(positions))
		return PositionalIndexLSM._encode_postings(merged)

	def add_document(self, doc_id: int, text: str, batch: Optional[Batch] = None) -> Batch:
		if batch is None:
			batch = {}
		for term, pos in self._processor.tokenize_with_positions(text):
			postings = batch.setdefault(term, {})
			postings.setdefault(doc_id, []).append(pos)
		self._all_docs.append(doc_id)
		return batch

	def commit_batch(self, batch: Batch) -> None:
		for term, postings in batch.items():
			current = self._lsm.get(term)
			merged = self._merge_postings(current, postings)
			self._lsm.put(term, self._encode_postings(merged))
		self._save_all_docs()
		self._save_metadata()

	def index_documents(self, docs: Iterable[Tuple[int, str]], flush_every: int = 1000) -> None:
		batch: Batch = {}
		count = 0
		for doc_id, text in docs:
			self.add_document(doc_id, text, batch=batch)
			count += 1
			if count % flush_every == 0:
				self.commit_batch(batch)
				batch = {}
		if batch:
			self.commit_batch(batch)

	def get_postings_for_term(self, term: str) -> Posting:
		term_norm = self._processor.normalize_term(term)
		if not term_norm:
			return {}
		return self._get_postings_for_normalized_term(term_norm)

	def _get_postings_for_normalized_term(self, term_norm: str) -> Posting:
		raw = self._lsm.get(term_norm)
		if not raw:
			return {}
		return self._decode_postings(raw)

	def phrase_query(self, phrase: str) -> List[int]:
		terms = self._processor.tokenize(phrase)
		if not terms:
			return []
		postings_list = [self._get_postings_for_normalized_term(term) for term in terms]
		if any(not p for p in postings_list):
			return []

		common_docs = set(postings_list[0].keys())
		for postings in postings_list[1:]:
			common_docs &= set(postings.keys())
		if not common_docs:
			return []

		result: List[int] = []
		for doc_id in sorted(common_docs):
			anchor = set(postings_list[0][doc_id])
			for offset in range(1, len(postings_list)):
				next_positions = set(postings_list[offset][doc_id])
				anchor = {p for p in anchor if (p + offset) in next_positions}
				if not anchor:
					break
			if anchor:
				result.append(doc_id)
		return result
