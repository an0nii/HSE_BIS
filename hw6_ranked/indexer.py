from __future__ import annotations

import json
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from heapq import nlargest
from typing import DefaultDict, Dict, Iterable, List, Tuple

from text_processing import TextProcessor


Posting = List[Tuple[int, int, float]]


@dataclass
class IndexConfig:
	index_dir: str
	language: str = "ru+en"
	use_stopwords: bool = True
	use_stemmer: bool = True
	champion_size: int = 16
	tier1_size: int = 24


class RankedIndex:
	def __init__(self, config: IndexConfig):
		self.config = config
		self._processor = TextProcessor(
			language=config.language,
			use_stopwords=config.use_stopwords,
			use_stemmer=config.use_stemmer,
		)
		self._postings_path = os.path.join(config.index_dir, "postings.json")
		self._meta_path = os.path.join(config.index_dir, "metadata.json")
		self._doc_norms_path = os.path.join(config.index_dir, "doc_norms.json")
		self._champions_path = os.path.join(config.index_dir, "champions.json")
		self._tiered_path = os.path.join(config.index_dir, "tiered.json")
		self._idf_path = os.path.join(config.index_dir, "idf.json")

		self._postings: Dict[str, Posting] = {}
		self._champions: Dict[str, List[int]] = {}
		self._tier1: Dict[str, List[int]] = {}
		self._tier2: Dict[str, List[int]] = {}
		self._idf: Dict[str, float] = {}
		self._doc_norms: Dict[int, float] = {}
		self._doc_count: int = 0
		self._load()

	def _load(self) -> None:
		if not os.path.exists(self._postings_path):
			return
		with open(self._postings_path, "r", encoding="utf-8") as f:
			raw_postings = json.load(f)
		self._postings = {
			term: [(int(doc), int(tf), float(wdt)) for doc, tf, wdt in items]
			for term, items in raw_postings.items()
		}

		with open(self._champions_path, "r", encoding="utf-8") as f:
			self._champions = {term: [int(d) for d in docs] for term, docs in json.load(f).items()}

		with open(self._tiered_path, "r", encoding="utf-8") as f:
			tiered = json.load(f)
		self._tier1 = {term: [int(d) for d in docs] for term, docs in tiered.get("tier1", {}).items()}
		self._tier2 = {term: [int(d) for d in docs] for term, docs in tiered.get("tier2", {}).items()}

		with open(self._idf_path, "r", encoding="utf-8") as f:
			self._idf = {term: float(val) for term, val in json.load(f).items()}

		with open(self._doc_norms_path, "r", encoding="utf-8") as f:
			self._doc_norms = {int(doc): float(n) for doc, n in json.load(f).items()}

		with open(self._meta_path, "r", encoding="utf-8") as f:
			meta = json.load(f)
		self._doc_count = int(meta.get("doc_count", 0))

	def _save(self) -> None:
		os.makedirs(self.config.index_dir, exist_ok=True)
		with open(self._postings_path, "w", encoding="utf-8") as f:
			json.dump(self._postings, f, ensure_ascii=False)
		with open(self._champions_path, "w", encoding="utf-8") as f:
			json.dump(self._champions, f, ensure_ascii=False)
		with open(self._tiered_path, "w", encoding="utf-8") as f:
			json.dump({"tier1": self._tier1, "tier2": self._tier2}, f, ensure_ascii=False)
		with open(self._idf_path, "w", encoding="utf-8") as f:
			json.dump(self._idf, f, ensure_ascii=False)
		with open(self._doc_norms_path, "w", encoding="utf-8") as f:
			json.dump(self._doc_norms, f, ensure_ascii=False)
		meta = {
			"doc_count": self._doc_count,
			"language": self.config.language,
			"use_stopwords": self.config.use_stopwords,
			"use_stemmer": self.config.use_stemmer,
			"champion_size": self.config.champion_size,
			"tier1_size": self.config.tier1_size,
		}
		with open(self._meta_path, "w", encoding="utf-8") as f:
			json.dump(meta, f, ensure_ascii=False, indent=2)

	@staticmethod
	def _tf_weight(tf: int) -> float:
		return 1.0 + math.log(tf)

	def build(self, docs: Iterable[Tuple[int, str]]) -> None:
		doc_term_tf: Dict[int, Counter[str]] = {}
		df: Counter[str] = Counter()

		for doc_id, text in docs:
			terms = self._processor.tokenize(text)
			if not terms:
				doc_term_tf[doc_id] = Counter()
				continue
			tf = Counter(terms)
			doc_term_tf[doc_id] = tf
			df.update(tf.keys())

		self._doc_count = len(doc_term_tf)
		if self._doc_count == 0:
			self._postings = {}
			self._champions = {}
			self._tier1 = {}
			self._tier2 = {}
			self._idf = {}
			self._doc_norms = {}
			self._save()
			return

		self._idf = {
			term: math.log((self._doc_count + 1.0) / (doc_freq + 1.0)) + 1.0
			for term, doc_freq in df.items()
		}

		postings_acc: DefaultDict[str, List[Tuple[int, int, float]]] = defaultdict(list)
		doc_norm_sq: DefaultDict[int, float] = defaultdict(float)

		for doc_id, tf_counter in doc_term_tf.items():
			for term, tf in tf_counter.items():
				wdt = self._tf_weight(tf) * self._idf[term]
				postings_acc[term].append((doc_id, tf, wdt))
				doc_norm_sq[doc_id] += wdt * wdt

		self._doc_norms = {doc_id: math.sqrt(v) for doc_id, v in doc_norm_sq.items()}
		self._postings = {term: sorted(items, key=lambda x: x[0]) for term, items in postings_acc.items()}

		self._build_champion_lists()
		self._build_tiered_index()
		self._save()

	def _build_champion_lists(self) -> None:
		self._champions = {}
		for term, postings in self._postings.items():
			top = nlargest(self.config.champion_size, postings, key=lambda x: x[2])
			self._champions[term] = [doc_id for doc_id, _, _ in top]

	def _build_tiered_index(self) -> None:
		self._tier1 = {}
		self._tier2 = {}
		for term, postings in self._postings.items():
			sorted_by_w = sorted(postings, key=lambda x: x[2], reverse=True)
			t1 = sorted_by_w[: self.config.tier1_size]
			t2 = sorted_by_w[self.config.tier1_size :]
			self._tier1[term] = [doc_id for doc_id, _, _ in t1]
			self._tier2[term] = [doc_id for doc_id, _, _ in t2]

	def _query_weights(self, query: str) -> Dict[str, float]:
		terms = self._processor.tokenize(query)
		if not terms:
			return {}
		tf_q = Counter(terms)
		weights: Dict[str, float] = {}
		for term, tf in tf_q.items():
			idf = self._idf.get(term)
			if idf is None:
				continue
			weights[term] = self._tf_weight(tf) * idf
		return weights

	def _score_docs(self, query_w: Dict[str, float], candidate_docs: set[int] | None = None) -> Dict[int, float]:
		scores: DefaultDict[int, float] = defaultdict(float)
		for term, wqt in query_w.items():
			for doc_id, _, wdt in self._postings.get(term, []):
				if candidate_docs is not None and doc_id not in candidate_docs:
					continue
				scores[doc_id] += wqt * wdt
		return scores

	def rank_tfidf(self, query: str, k: int = 10) -> List[Tuple[int, float]]:
		query_w = self._query_weights(query)
		if not query_w:
			return []
		scores = self._score_docs(query_w)
		return nlargest(k, scores.items(), key=lambda x: x[1])

	def rank_vector_space(self, query: str, k: int = 10) -> List[Tuple[int, float]]:
		query_w = self._query_weights(query)
		if not query_w:
			return []
		dot_scores = self._score_docs(query_w)
		q_norm = math.sqrt(sum(v * v for v in query_w.values()))
		if q_norm == 0.0:
			return []

		cos_scores: List[Tuple[int, float]] = []
		for doc_id, dot in dot_scores.items():
			d_norm = self._doc_norms.get(doc_id, 0.0)
			if d_norm == 0.0:
				continue
			cos_scores.append((doc_id, dot / (q_norm * d_norm)))
		return nlargest(k, cos_scores, key=lambda x: x[1])

	def rank_inexact_topk(self, query: str, k: int = 10) -> List[Tuple[int, float]]:
		query_w = self._query_weights(query)
		if not query_w:
			return []

		candidate_docs: set[int] = set()
		for term in query_w:
			candidate_docs.update(self._champions.get(term, []))
			candidate_docs.update(self._tier1.get(term, []))

		if not candidate_docs:
			return []

		# First pass: fast approximate ranking on champion+tier1 candidates only.
		dot_scores = self._score_docs(query_w, candidate_docs=candidate_docs)
		q_norm = math.sqrt(sum(v * v for v in query_w.values()))
		approx_scores: List[Tuple[int, float]] = []
		for doc_id, dot in dot_scores.items():
			d_norm = self._doc_norms.get(doc_id, 0.0)
			if d_norm == 0.0:
				continue
			approx_scores.append((doc_id, dot / (q_norm * d_norm)))
		approx_scores.sort(key=lambda x: x[1], reverse=True)
		if len(approx_scores) >= k:
			return approx_scores[:k]

		# Fallback: extend candidates with tier2 and recompute quickly if candidates were too few.
		extra: set[int] = set()
		for term in query_w:
			extra.update(self._tier2.get(term, []))
		if not extra:
			return approx_scores
		candidate_docs |= extra
		dot_scores = self._score_docs(query_w, candidate_docs=candidate_docs)
		rescored: List[Tuple[int, float]] = []
		for doc_id, dot in dot_scores.items():
			d_norm = self._doc_norms.get(doc_id, 0.0)
			if d_norm == 0.0:
				continue
			rescored.append((doc_id, dot / (q_norm * d_norm)))
		return nlargest(k, rescored, key=lambda x: x[1])
