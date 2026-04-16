from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set, Tuple


_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+", re.UNICODE)


@dataclass
class TextProcessor:
	language: str = "ru+en"
	use_stopwords: bool = True
	use_stemmer: bool = True

	def __post_init__(self) -> None:
		self._stopwords = self._load_stopwords(self.language) if self.use_stopwords else set()
		self._stemmer = self._load_stemmer(self.language) if self.use_stemmer else None

	@staticmethod
	def _load_stopwords(language: str) -> Set[str]:
		try:
			from nltk.corpus import stopwords
		except Exception:
			import nltk

			nltk.download("stopwords", quiet=True)
			from nltk.corpus import stopwords

		langs = []
		if language in ("ru", "russian", "ru+en"):
			langs.append("russian")
		if language in ("en", "english", "ru+en"):
			langs.append("english")
		if not langs:
			langs.append(language)

		stop: Set[str] = set()
		for lang in langs:
			try:
				stop.update(stopwords.words(lang))
			except OSError:
				import nltk

				nltk.download("stopwords", quiet=True)
				stop.update(stopwords.words(lang))
		return stop

	@staticmethod
	def _load_stemmer(language: str):
		from snowballstemmer import stemmer

		if language in ("ru", "russian"):
			return stemmer("russian")
		if language in ("en", "english"):
			return stemmer("english")
		if language == "ru+en":
			return {"ru": stemmer("russian"), "en": stemmer("english")}
		return stemmer(language)

	def _stem(self, token: str) -> str:
		if not self._stemmer:
			return token
		if isinstance(self._stemmer, dict):
			if re.search(r"[А-Яа-яЁё]", token):
				return self._stemmer["ru"].stemWord(token)
			return self._stemmer["en"].stemWord(token)
		return self._stemmer.stemWord(token)

	def tokenize(self, text: str) -> List[str]:
		parts = [m.group(0).lower() for m in _TOKEN_RE.finditer(text)]
		out: List[str] = []
		for token in parts:
			if token in self._stopwords:
				continue
			out.append(self._stem(token))
		return out

	def tokenize_with_positions(self, text: str) -> List[Tuple[str, int]]:
		parts = [m.group(0).lower() for m in _TOKEN_RE.finditer(text)]
		out: List[Tuple[str, int]] = []
		pos = 0
		for token in parts:
			if token in self._stopwords:
				continue
			out.append((self._stem(token), pos))
			pos += 1
		return out

	def normalize_term(self, term: str) -> Optional[str]:
		tokens = self.tokenize(term)
		if not tokens:
			return None
		return tokens[0]

	def normalize_terms(self, terms: Iterable[str]) -> List[str]:
		out: List[str] = []
		for t in terms:
			n = self.normalize_term(t)
			if n:
				out.append(n)
		return out
