from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from pyroaring import BitMap

from date_utils import DATE_MIN, DATE_MAX, format_date_key, parse_date, parse_range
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


class DateAwareIndex:
	def __init__(self, config: IndexConfig):
		self.config = config
		self._processor = TextProcessor(
			language=config.language,
			use_stopwords=config.use_stopwords,
			use_stemmer=config.use_stemmer,
		)
		self._term_index = LSMTree(os.path.join(config.index_dir, "term_index"), memtable_max=config.memtable_max)
		self._date_index = LSMTree(os.path.join(config.index_dir, "date_index"), memtable_max=config.memtable_max)
		self._start_index = LSMTree(os.path.join(config.index_dir, "start_index"), memtable_max=config.memtable_max)
		self._end_index = LSMTree(os.path.join(config.index_dir, "end_index"), memtable_max=config.memtable_max)
		self._all_docs_path = os.path.join(config.index_dir, "all_docs.rb")
		self._open_end_path = os.path.join(config.index_dir, "open_end.rb")
		self._all_docs = self._load_bitmap(self._all_docs_path)
		self._open_end = self._load_bitmap(self._open_end_path)

	def _load_bitmap(self, path: str) -> BitMap:
		if not os.path.exists(path):
			return BitMap()
		with open(path, "rb") as f:
			return BitMap.deserialize(f.read())

	def _save_bitmap(self, path: str, bm: BitMap) -> None:
		with open(path, "wb") as f:
			f.write(bm.serialize())

	def close(self) -> None:
		self._term_index.close()
		self._date_index.close()
		self._start_index.close()
		self._end_index.close()

	def compact(self) -> None:
		self._term_index.compact()
		self._date_index.compact()
		self._start_index.compact()
		self._end_index.compact()

	def _put_bitmap(self, tree: LSMTree, key: str, bm: BitMap) -> None:
		current = tree.get(key)
		if current:
			old_bm = BitMap.deserialize(bitmap_from_str(current))
			bm |= old_bm
		tree.put(key, bitmap_to_str(bm.serialize()))

	def add_document(
		self,
		doc_id: int,
		text: str,
		date: Optional[str] = None,
		start_date: Optional[str] = None,
		end_date: Optional[str] = None,
		term_batch: Optional[Dict[str, BitMap]] = None,
		date_batch: Optional[Dict[str, BitMap]] = None,
		start_batch: Optional[Dict[str, BitMap]] = None,
		end_batch: Optional[Dict[str, BitMap]] = None,
	) -> Tuple[Dict[str, BitMap], Dict[str, BitMap], Dict[str, BitMap], Dict[str, BitMap]]:
		terms = set(self._processor.tokenize(text))
		term_batch = term_batch or {}
		date_batch = date_batch or {}
		start_batch = start_batch or {}
		end_batch = end_batch or {}

		for term in terms:
			term_batch.setdefault(term, BitMap()).add(doc_id)

		if date:
			key = format_date_key(parse_date(date))
			date_batch.setdefault(key, BitMap()).add(doc_id)

		if start_date:
			key = format_date_key(parse_date(start_date))
			start_batch.setdefault(key, BitMap()).add(doc_id)

		if end_date:
			key = format_date_key(parse_date(end_date))
			end_batch.setdefault(key, BitMap()).add(doc_id)
		else:
			self._open_end.add(doc_id)

		self._all_docs.add(doc_id)
		return term_batch, date_batch, start_batch, end_batch

	def commit_batch(
		self,
		term_batch: Dict[str, BitMap],
		date_batch: Dict[str, BitMap],
		start_batch: Dict[str, BitMap],
		end_batch: Dict[str, BitMap],
	) -> None:
		for key, bm in term_batch.items():
			self._put_bitmap(self._term_index, key, bm)
		for key, bm in date_batch.items():
			self._put_bitmap(self._date_index, key, bm)
		for key, bm in start_batch.items():
			self._put_bitmap(self._start_index, key, bm)
		for key, bm in end_batch.items():
			self._put_bitmap(self._end_index, key, bm)

		self._save_bitmap(self._all_docs_path, self._all_docs)
		self._save_bitmap(self._open_end_path, self._open_end)

	def index_documents(
		self,
		docs: Iterable[Tuple[int, str]],
		date_map: Dict[int, Dict[str, Optional[str]]],
		flush_every: int = 1000,
	) -> None:
		term_batch: Dict[str, BitMap] = {}
		date_batch: Dict[str, BitMap] = {}
		start_batch: Dict[str, BitMap] = {}
		end_batch: Dict[str, BitMap] = {}

		count = 0
		for doc_id, text in docs:
			meta = date_map.get(doc_id, {})
			term_batch, date_batch, start_batch, end_batch = self.add_document(
				doc_id,
				text,
				date=meta.get("date"),
				start_date=meta.get("start_date"),
				end_date=meta.get("end_date"),
				term_batch=term_batch,
				date_batch=date_batch,
				start_batch=start_batch,
				end_batch=end_batch,
			)
			count += 1
			if count % flush_every == 0:
				self.commit_batch(term_batch, date_batch, start_batch, end_batch)
				term_batch, date_batch, start_batch, end_batch = {}, {}, {}, {}
		if term_batch or date_batch or start_batch or end_batch:
			self.commit_batch(term_batch, date_batch, start_batch, end_batch)

	def _range_union(self, tree: LSMTree, start: int, end: int) -> BitMap:
		start_k = format_date_key(start)
		end_k = format_date_key(end)
		result = BitMap()
		for _, encoded in tree.range_scan(start_k, end_k):
			result |= BitMap.deserialize(bitmap_from_str(encoded))
		return result

	def date_range(self, start: int, end: int) -> BitMap:
		return self._range_union(self._date_index, start, end)

	def appeared_range(self, start: int, end: int) -> BitMap:
		return self._range_union(self._start_index, start, end)

	def valid_in_range(self, start: int, end: int) -> BitMap:
		start_le_end = self._range_union(self._start_index, DATE_MIN, end)
		end_lt_start = self._range_union(self._end_index, DATE_MIN, max(DATE_MIN, start - 1))
		end_ge_start = self._all_docs - end_lt_start
		return start_le_end & end_ge_start

	def term_search(self, term: str) -> BitMap:
		term_norm = self._processor.normalize_term(term)
		if not term_norm:
			return BitMap()
		value = self._term_index.get(term_norm)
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
				stack.append(self._eval_operand(token))

		if len(stack) != 1:
			raise ValueError("Некорректная булева формула")
		return list(stack[0])

	def _eval_operand(self, token: str) -> BitMap:
		lower = token.lower()
		if lower.startswith("date:["):
			inner = token[token.find("[") + 1 : token.rfind("]")]
			start, end = parse_range(inner)
			return self.date_range(start, end)
		if lower.startswith("valid:["):
			inner = token[token.find("[") + 1 : token.rfind("]")]
			start, end = parse_range(inner)
			return self.valid_in_range(start, end)
		if lower.startswith("appeared:["):
			inner = token[token.find("[") + 1 : token.rfind("]")]
			start, end = parse_range(inner)
			return self.appeared_range(start, end)
		return self.term_search(token)
