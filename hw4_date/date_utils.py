from __future__ import annotations

import datetime as dt
from typing import Optional, Tuple


DATE_MIN = 0
DATE_MAX = 99991231


def parse_date(value: str) -> int:
	value = value.strip()
	try:
		d = dt.date.fromisoformat(value)
		return d.year * 10000 + d.month * 100 + d.day
	except ValueError as exc:
		raise ValueError(f"Неверный формат даты: {value}") from exc


def parse_range(expr: str) -> Tuple[int, int]:
	parts = expr.split("TO")
	if len(parts) != 2:
		raise ValueError("Диапазон должен быть в формате [YYYY-MM-DD TO YYYY-MM-DD]")
	start = parse_date(parts[0].strip())
	end = parse_date(parts[1].strip())
	if start > end:
		raise ValueError("Начальная дата больше конечной")
	return start, end


def format_date_key(value: int) -> str:
	return f"{value:08d}"


def clamp_date(value: Optional[int]) -> int:
	if value is None:
		return DATE_MIN
	return value
