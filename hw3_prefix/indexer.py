from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

from pyroaring import BitMap

from lsm_store import LSMTree, bitmap_from_str, bitmap_to_str
from text_processing import TextProcessor


@dataclass
class IndexConfig:
	index_dir: str
	memtable_max: int = 1000
	language: str = "ru+en"
	use_stopwords: bool = True
	use_stemmer: bool = True
	k: int = 3


class PrefixWildcardIndex:
	def __init__(self, config: IndexConfig):
		self.config = config
		self._processor = TextProcessor(
			language=config.language,
			use_stopwords=config.use_stopwords,
			use_stemmer=config.use_stemmer,
		)
		self._term_index = LSMTree(os.path.join(config.index_dir, "term_index"), memtable_max=config.memtable_max)
		self._kgram_index = LSMTree(os.path.join(config.index_dir, "kgram_index"), memtable_max=config.memtable_max)
		self._terms_path = os.path.join(config.index_dir, "terms.json")
		self._term_list, self._term_to_id = self._load_terms()

	def close(self) -> None:
		self._term_index.close()
		self._kgram_index.close()

	def compact(self) -> None:
		self._term_index.compact()
		self._kgram_index.compact()

	def _load_terms(self) -> Tuple[List[str], Dict[str, int]]:
		if not os.path.exists(self._terms_path):
			return [], {}
		with open(self._terms_path, "r", encoding="utf-8") as f:
			terms = json.load(f)
		term_to_id = {t: i for i, t in enumerate(terms)}
		return terms, term_to_id

	def _save_terms(self) -> None:
		with open(self._terms_path, "w", encoding="utf-8") as f:
			json.dump(self._term_list, f, ensure_ascii=False, indent=2)

	def _get_or_add_term_id(self, term: str) -> int:
		if term in self._term_to_id:
			return self._term_to_id[term]
		term_id = len(self._term_list)
		self._term_list.append(term)
		self._term_to_id[term] = term_id
		return term_id

	def _term_bitmap_get(self, key: str) -> BitMap:
		value = self._term_index.get(key)
		if not value:
			return BitMap()
		return BitMap.deserialize(bitmap_from_str(value))

	def _kgram_bitmap_get(self, key: str) -> BitMap:
		value = self._kgram_index.get(key)
		if not value:
			return BitMap()
		return BitMap.deserialize(bitmap_from_str(value))

	def _kgrams(self, term: str, k: int) -> List[str]:
		padded = f"${term}$"
		if len(padded) < k:
			return [padded]
		return [padded[i : i + k] for i in range(len(padded) - k + 1)]

	def _pattern_kgrams(self, pattern: str, k: int) -> List[str]:
		if not pattern:
			return []
		parts = pattern.split("*")
		grams: Set[str] = set()
		if not pattern.startswith("*") and parts[0]:
			for g in self._kgrams(f"{parts[0]}", k):
				grams.add(g)
		for mid in parts[1:-1]:
			if mid:
				if len(mid) < k:
					continue
				for i in range(len(mid) - k + 1):
					grams.add(mid[i : i + k])
		if not pattern.endswith("*") and parts[-1]:
			for g in self._kgrams(f"{parts[-1]}", k):
				grams.add(g)
		if not grams and pattern:
			for part in parts:
				if len(part) >= k:
					for i in range(len(part) - k + 1):
						grams.add(part[i : i + k])
		return sorted(grams)

	def _normalize_pattern(self, pattern: str) -> str:
		clean = re.sub(r"[^A-Za-zА-Яа-яЁё0-9*]", "", pattern.lower())
		if "*" not in clean:
			term = self._processor.normalize_term(clean)
			return term or clean
		parts = clean.split("*")
		norm_parts: List[str] = []
		for part in parts:
			if not part:
				norm_parts.append("")
				continue
			term = self._processor.normalize_term(part)
			norm_parts.append(term or part)
		return "*".join(norm_parts)

	def add_document(
		self,
		doc_id: int,
		text: str,
		term_batch: Optional[Dict[str, BitMap]] = None,
		kgram_batch: Optional[Dict[str, BitMap]] = None,
	) -> Tuple[Dict[str, BitMap], Dict[str, BitMap]]:
		terms = set(self._processor.tokenize(text))
		term_batch = term_batch or {}
		kgram_batch = kgram_batch or {}

		for term in terms:
			term_batch.setdefault(term, BitMap()).add(doc_id)
			term_id = self._get_or_add_term_id(term)
			for gram in self._kgrams(term, self.config.k):
				key = f"KG:{gram}"
				kgram_batch.setdefault(key, BitMap()).add(term_id)
		return term_batch, kgram_batch

	def commit_batch(self, term_batch: Dict[str, BitMap], kgram_batch: Dict[str, BitMap]) -> None:
		for term, bm in term_batch.items():
			current = self._term_index.get(term)
			if current:
				old_bm = BitMap.deserialize(bitmap_from_str(current))
				bm |= old_bm
			self._term_index.put(term, bitmap_to_str(bm.serialize()))

		for gram, bm in kgram_batch.items():
			current = self._kgram_index.get(gram)
			if current:
				old_bm = BitMap.deserialize(bitmap_from_str(current))
				bm |= old_bm
			self._kgram_index.put(gram, bitmap_to_str(bm.serialize()))

		self._save_terms()

	def index_documents(self, docs: Iterable[Tuple[int, str]], flush_every: int = 1000) -> None:
		term_batch: Dict[str, BitMap] = {}
		kgram_batch: Dict[str, BitMap] = {}
		count = 0
		for doc_id, text in docs:
			term_batch, kgram_batch = self.add_document(doc_id, text, term_batch, kgram_batch)
			count += 1
			if count % flush_every == 0:
				self.commit_batch(term_batch, kgram_batch)
				term_batch, kgram_batch = {}, {}
		if term_batch or kgram_batch:
			self.commit_batch(term_batch, kgram_batch)

	def prefix_search(self, prefix: str) -> List[int]:
		term = self._processor.normalize_term(prefix) or prefix.lower()
		start = term
		end = f"{term}\uffff"
		matches = self._term_index.range_scan(start, end)
		result = BitMap()
		for _, encoded in matches:
			result |= BitMap.deserialize(bitmap_from_str(encoded))
		return list(result)

	def wildcard_search(self, pattern: str) -> List[int]:
		pattern_norm = self._normalize_pattern(pattern)
		if not pattern_norm:
			return []
		grams = self._pattern_kgrams(pattern_norm, self.config.k)

		candidates: Optional[BitMap] = None
		for gram in grams:
			bm = self._kgram_bitmap_get(f"KG:{gram}")
			candidates = bm if candidates is None else (candidates & bm)
			if not candidates:
				return []

		if candidates is None:
			candidates = BitMap(range(len(self._term_list)))

		regex = "^" + re.escape(pattern_norm).replace("\\*", ".*") + "$"
		compiled = re.compile(regex)
		result = BitMap()
		for term_id in candidates:
			term = self._term_list[term_id]
			if compiled.match(term):
				encoded = self._term_index.get(term)
				if encoded:
					result |= BitMap.deserialize(bitmap_from_str(encoded))
		return list(result)
