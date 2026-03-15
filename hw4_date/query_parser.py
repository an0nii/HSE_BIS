from __future__ import annotations

import re
from typing import List


_TOKEN_RE = re.compile(
	r"\(|\)|AND|OR|NOT|date:\[[^\]]+\]|valid:\[[^\]]+\]|appeared:\[[^\]]+\]|[^\s()]+",
	re.IGNORECASE,
)


def tokenize_query(expr: str) -> List[str]:
	return [t for t in _TOKEN_RE.findall(expr) if t.strip()]


def _is_operator(token: str) -> bool:
	return token.upper() in {"AND", "OR", "NOT"}


def _is_operand(token: str) -> bool:
	return token not in ("(", ")") and not _is_operator(token)


def _insert_implicit_and(tokens: List[str]) -> List[str]:
	out: List[str] = []
	for i, tok in enumerate(tokens):
		if i > 0:
			prev = tokens[i - 1]
			if (
				(prev == ")" or _is_operand(prev))
				and (tok == "(" or _is_operand(tok))
			):
				out.append("AND")
		out.append(tok)
	return out


def to_rpn(expr: str) -> List[str]:
	prec = {"NOT": 3, "AND": 2, "OR": 1}
	tokens = _insert_implicit_and(tokenize_query(expr))
	output: List[str] = []
	stack: List[str] = []

	for tok in tokens:
		up = tok.upper()
		if up in prec:
			while stack and stack[-1] != "(" and prec.get(stack[-1], 0) >= prec[up]:
				output.append(stack.pop())
			stack.append(up)
		elif tok == "(":
			stack.append(tok)
		elif tok == ")":
			while stack and stack[-1] != "(":
				output.append(stack.pop())
			if not stack:
				raise ValueError("Неверные скобки в запросе")
			stack.pop()
		else:
			output.append(tok)

	while stack:
		if stack[-1] in ("(", ")"):
			raise ValueError("Неверные скобки в запросе")
		output.append(stack.pop())
	return output
