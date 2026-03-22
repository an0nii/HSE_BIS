from __future__ import annotations

import base64
import hashlib
import os
import random
import struct
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, List, Optional, Tuple

from pyroaring import BitMap

def _ensure_dir(path: str) -> None:
	os.makedirs(path, exist_ok=True)


def _hash64(data: bytes, seed: int) -> int:
	h = hashlib.blake2b(data, digest_size=8, person=seed.to_bytes(4, "little"))
	return struct.unpack("<Q", h.digest())[0]


@dataclass
class BloomFilter:
	m: int
	k: int
	bits: bytearray

	@classmethod
	def create(cls, n: int, fp_rate: float = 0.01) -> "BloomFilter":
		import math

		if n <= 0:
			m = 8
			k = 1
		else:
			m = max(8, int(-n * math.log(fp_rate) / (math.log(2) ** 2)))
			k = max(1, int((m / n) * math.log(2)))
		bits = bytearray((m + 7) // 8)
		return cls(m=m, k=k, bits=bits)

	def _set_bit(self, idx: int) -> None:
		self.bits[idx >> 3] |= 1 << (idx & 7)

	def _get_bit(self, idx: int) -> int:
		return (self.bits[idx >> 3] >> (idx & 7)) & 1

	def add(self, key: bytes) -> None:
		h1 = _hash64(key, 0xA1B2C3D4)
		h2 = _hash64(key, 0x1A2B3C4D)
		for i in range(self.k):
			idx = (h1 + i * h2) % self.m
			self._set_bit(idx)

	def might_contain(self, key: bytes) -> bool:
		h1 = _hash64(key, 0xA1B2C3D4)
		h2 = _hash64(key, 0x1A2B3C4D)
		for i in range(self.k):
			idx = (h1 + i * h2) % self.m
			if self._get_bit(idx) == 0:
				return False
		return True

	def save(self, path: str) -> None:
		with open(path, "wb") as f:
			f.write(struct.pack("<QQ", self.m, self.k))
			f.write(self.bits)

	@classmethod
	def load(cls, path: str) -> "BloomFilter":
		with open(path, "rb") as f:
			header = f.read(16)
			if len(header) != 16:
				raise ValueError("Неверный формат Блум-фильтра")
			m, k = struct.unpack("<QQ", header)
			bits = bytearray(f.read())
		return cls(m=m, k=k, bits=bits)


class SSTable:
	def __init__(self, dir_path: str, table_id: int):
		self.dir_path = dir_path
		self.table_id = table_id
		self.data_path = os.path.join(dir_path, f"data_{table_id}.sst")
		self.index_path = os.path.join(dir_path, f"index_{table_id}.idx")
		self.offsets_path = os.path.join(dir_path, f"offsets_{table_id}.ofs")
		self.bloom_path = os.path.join(dir_path, f"bloom_{table_id}.blm")
		self.data_f = open(self.data_path, "rb")
		self.index_f = open(self.index_path, "rb")
		self.offsets_f = open(self.offsets_path, "rb")
		self.bloom = BloomFilter.load(self.bloom_path)
		self.count = self._read_count()

	@classmethod
	def build(cls, dir_path: str, table_id: int, items: Iterable[Tuple[str, str]]) -> "SSTable":
		_ensure_dir(dir_path)
		data_path = os.path.join(dir_path, f"data_{table_id}.sst")
		index_path = os.path.join(dir_path, f"index_{table_id}.idx")
		offsets_path = os.path.join(dir_path, f"offsets_{table_id}.ofs")
		bloom_path = os.path.join(dir_path, f"bloom_{table_id}.blm")

		sorted_items = sorted(items, key=lambda kv: kv[0])
		bloom = BloomFilter.create(len(sorted_items))

		offsets: List[int] = []
		with open(data_path, "wb") as data_f, open(index_path, "wb") as index_f:
			for key, value in sorted_items:
				key_b = key.encode("utf-8")
				value_b = value.encode("utf-8")
				bloom.add(key_b)

				data_offset = data_f.tell()
				data_f.write(struct.pack("<II", len(key_b), len(value_b)))
				data_f.write(key_b)
				data_f.write(value_b)

				idx_offset = index_f.tell()
				index_f.write(struct.pack("<I", len(key_b)))
				index_f.write(key_b)
				index_f.write(struct.pack("<Q", data_offset))
				offsets.append(idx_offset)

		with open(offsets_path, "wb") as offsets_f:
			offsets_f.write(struct.pack("<Q", len(offsets)))
			for off in offsets:
				offsets_f.write(struct.pack("<Q", off))

		bloom.save(bloom_path)
		return cls(dir_path, table_id)

	def close(self) -> None:
		self.data_f.close()
		self.index_f.close()
		self.offsets_f.close()

	def _read_count(self) -> int:
		self.offsets_f.seek(0)
		raw = self.offsets_f.read(8)
		if len(raw) != 8:
			return 0
		return struct.unpack("<Q", raw)[0]

	def _read_offset(self, idx: int) -> int:
		self.offsets_f.seek(8 + idx * 8)
		raw = self.offsets_f.read(8)
		if len(raw) != 8:
			raise IndexError("Offset out of range")
		return struct.unpack("<Q", raw)[0]

	def _read_index_record(self, idx: int) -> Tuple[bytes, int]:
		offset = self._read_offset(idx)
		self.index_f.seek(offset)
		raw_len = self.index_f.read(4)
		if len(raw_len) != 4:
			raise IndexError("Index out of range")
		key_len = struct.unpack("<I", raw_len)[0]
		key_b = self.index_f.read(key_len)
		data_off_raw = self.index_f.read(8)
		data_offset = struct.unpack("<Q", data_off_raw)[0]
		return key_b, data_offset

	def _read_value_at(self, data_offset: int) -> str:
		self.data_f.seek(data_offset)
		raw = self.data_f.read(8)
		key_len, value_len = struct.unpack("<II", raw)
		self.data_f.seek(key_len, os.SEEK_CUR)
		value_b = self.data_f.read(value_len)
		return value_b.decode("utf-8")

	def get(self, key: str) -> Optional[str]:
		key_b = key.encode("utf-8")
		if not self.bloom.might_contain(key_b):
			return None
		lo, hi = 0, self.count
		while lo < hi:
			mid = (lo + hi) // 2
			mid_key, data_offset = self._read_index_record(mid)
			if mid_key == key_b:
				return self._read_value_at(data_offset)
			if mid_key < key_b:
				lo = mid + 1
			else:
				hi = mid
		return None

	def _lower_bound(self, key_b: bytes) -> int:
		lo, hi = 0, self.count
		while lo < hi:
			mid = (lo + hi) // 2
			mid_key, _ = self._read_index_record(mid)
			if mid_key < key_b:
				lo = mid + 1
			else:
				hi = mid
		return lo

	def range_scan(self, start: str, end: str) -> List[Tuple[str, str]]:
		if self.count == 0:
			return []
		start_b = start.encode("utf-8")
		end_b = end.encode("utf-8")
		pos = self._lower_bound(start_b)
		out: List[Tuple[str, str]] = []
		while pos < self.count:
			key_b, data_offset = self._read_index_record(pos)
			if key_b > end_b:
				break
			value = self._read_value_at(data_offset)
			out.append((key_b.decode("utf-8"), value))
			pos += 1
		return out


class _TreapNode:
	__slots__ = ("key", "value", "prio", "left", "right")

	def __init__(self, key: str, value: str, prio: int) -> None:
		self.key = key
		self.value = value
		self.prio = prio
		self.left: Optional["_TreapNode"] = None
		self.right: Optional["_TreapNode"] = None


class MemTableTreap:
	def __init__(self) -> None:
		self.root: Optional[_TreapNode] = None
		self.count = 0

	def __len__(self) -> int:
		return self.count

	def _rotate_right(self, y: _TreapNode) -> _TreapNode:
		x = y.left
		y.left = x.right
		x.right = y
		return x

	def _rotate_left(self, x: _TreapNode) -> _TreapNode:
		y = x.right
		x.right = y.left
		y.left = x
		return y

	def _insert(self, node: Optional[_TreapNode], key: str, value: str) -> Tuple[_TreapNode, bool]:
		if node is None:
			return _TreapNode(key, value, random.randint(1, 1_000_000_000)), True
		if key == node.key:
			node.value = value
			return node, False
		if key < node.key:
			node.left, inserted = self._insert(node.left, key, value)
			if node.left.prio < node.prio:
				node = self._rotate_right(node)
			return node, inserted
		node.right, inserted = self._insert(node.right, key, value)
		if node.right.prio < node.prio:
			node = self._rotate_left(node)
		return node, inserted

	def put(self, key: str, value: str) -> None:
		self.root, inserted = self._insert(self.root, key, value)
		if inserted:
			self.count += 1

	def get(self, key: str) -> Optional[str]:
		node = self.root
		while node is not None:
			if key == node.key:
				return node.value
			if key < node.key:
				node = node.left
			else:
				node = node.right
		return None

	def items(self) -> Iterable[Tuple[str, str]]:
		stack: List[_TreapNode] = []
		node = self.root
		while stack or node:
			while node:
				stack.append(node)
				node = node.left
			node = stack.pop()
			yield node.key, node.value
			node = node.right

	def range_scan(self, start: str, end: str) -> Iterable[Tuple[str, str]]:
		stack: List[_TreapNode] = []
		node = self.root
		while stack or node:
			while node:
				stack.append(node)
				node = node.left
			node = stack.pop()
			if node.key < start:
				node = node.right
				continue
			if node.key > end:
				break
			yield node.key, node.value
			node = node.right

	def clear(self) -> None:
		self.root = None
		self.count = 0


class LSMTree:
	def __init__(self, dir_path: str, memtable_max: int = 1000, compact_threshold: int = 4):
		self.dir_path = dir_path
		_ensure_dir(dir_path)
		self.memtable = MemTableTreap()
		self.memtable_max = memtable_max
		self.compact_threshold = max(2, compact_threshold)
		self.sstables: List[SSTable] = []
		self._next_id = 1
		self._load_existing()

	def _load_existing(self) -> None:
		files = os.listdir(self.dir_path)
		ids = []
		for name in files:
			if name.startswith("data_") and name.endswith(".sst"):
				try:
					ids.append(int(name.split("_")[1].split(".")[0]))
				except ValueError:
					continue

		for table_id in sorted(ids, reverse=True):
			self.sstables.append(SSTable(self.dir_path, table_id))
		if ids:
			self._next_id = max(ids) + 1

	def close(self) -> None:
		for sst in self.sstables:
			sst.close()

	def put(self, key: str, value: str) -> None:
		self.memtable.put(key, value)
		if len(self.memtable) >= self.memtable_max:
			self.flush()

	def flush(self) -> None:
		if not self.memtable:
			return
		table_id = self._next_id
		self._next_id += 1
		sst = SSTable.build(self.dir_path, table_id, self.memtable.items())
		self.sstables.insert(0, sst)
		self.memtable.clear()
		if len(self.sstables) >= self.compact_threshold:
			self._compact_without_flush()

	def compact(self) -> None:
		self.flush()
		self._compact_without_flush()

	def _compact_without_flush(self) -> None:
		if len(self.sstables) < 2:
			return
		new_id = self._next_id
		self._next_id += 1
		compacted = compact_sstables(self.dir_path, self.sstables, new_id)
		if compacted is not None:
			self.sstables = [compacted]

	def get(self, key: str) -> Optional[str]:
		val = self.memtable.get(key)
		if val is not None:
			return val
		for sst in self.sstables:
			val = sst.get(key)
			if val is not None:
				return val
		return None

	def range_scan(self, start: str, end: str, limit: Optional[int] = None) -> List[Tuple[str, str]]:
		result: List[Tuple[str, str]] = []
		seen: set[str] = set()
		for key, value in self.memtable.range_scan(start, end):
			result.append((key, value))
			seen.add(key)
		for sst in self.sstables:
			for key, value in sst.range_scan(start, end):
				if key not in seen:
					result.append((key, value))
					seen.add(key)
				if limit is not None and len(result) >= limit:
					break
			if limit is not None and len(result) >= limit:
				break
		items = sorted(result, key=lambda kv: kv[0])
		if limit is not None:
			return items[:limit]
		return items


class _IterSSTable:
	def __init__(self, sst: SSTable) -> None:
		self._sst = sst
		self._idx = 0

	def __iter__(self) -> "_IterSSTable":
		return self

	def __next__(self) -> Tuple[str, str]:
		if self._idx >= self._sst.count:
			raise StopIteration
		key_b, data_offset = self._sst._read_index_record(self._idx)
		value = self._sst._read_value_at(data_offset)
		self._idx += 1
		return key_b.decode("utf-8"), value


def _merge_sorted_iters(
	iters: List[Iterator[Tuple[str, str]]],
	merge_values: Optional[Callable[[str, List[str]], str]] = None,
) -> Iterator[Tuple[str, str]]:
	import heapq

	heap: List[Tuple[str, int, str, Iterator[Tuple[str, str]]]] = []
	for i, it in enumerate(iters):
		try:
			key, value = next(it)
			heapq.heappush(heap, (key, i, value, it))
		except StopIteration:
			continue

	while heap:
		key, idx, value, it = heapq.heappop(heap)
		chosen_key = key
		chosen_value = value
		chosen_idx = idx
		dupes: List[Tuple[str, int, str, Iterator[Tuple[str, str]]]] = []

		while heap and heap[0][0] == chosen_key:
			dupes.append(heapq.heappop(heap))

		if dupes:
			if merge_values is not None:
				values = [chosen_value]
				values.extend(d_value for _, _, d_value, _ in dupes)
				chosen_value = merge_values(chosen_key, values)
			for d_key, d_idx, d_value, d_it in dupes:
				if merge_values is None and d_idx < chosen_idx:
					chosen_idx = d_idx
					chosen_value = d_value
				try:
					n_key, n_value = next(d_it)
					heapq.heappush(heap, (n_key, d_idx, n_value, d_it))
				except StopIteration:
					pass

		yield chosen_key, chosen_value

		try:
			n_key, n_value = next(it)
			heapq.heappush(heap, (n_key, idx, n_value, it))
		except StopIteration:
			pass


def _write_compacted_sstable(dir_path: str, table_id: int, items: Iterable[Tuple[str, str]], approx_count: int) -> SSTable:
	_ensure_dir(dir_path)
	data_path = os.path.join(dir_path, f"data_{table_id}.sst")
	index_path = os.path.join(dir_path, f"index_{table_id}.idx")
	offsets_path = os.path.join(dir_path, f"offsets_{table_id}.ofs")
	bloom_path = os.path.join(dir_path, f"bloom_{table_id}.blm")

	bloom = BloomFilter.create(max(1, approx_count))
	offsets: List[int] = []

	with open(data_path, "wb") as data_f, open(index_path, "wb") as index_f:
		for key, value in items:
			key_b = key.encode("utf-8")
			value_b = value.encode("utf-8")
			bloom.add(key_b)

			data_offset = data_f.tell()
			data_f.write(struct.pack("<II", len(key_b), len(value_b)))
			data_f.write(key_b)
			data_f.write(value_b)

			idx_offset = index_f.tell()
			index_f.write(struct.pack("<I", len(key_b)))
			index_f.write(key_b)
			index_f.write(struct.pack("<Q", data_offset))
			offsets.append(idx_offset)

	with open(offsets_path, "wb") as offsets_f:
		offsets_f.write(struct.pack("<Q", len(offsets)))
		for off in offsets:
			offsets_f.write(struct.pack("<Q", off))

	bloom.save(bloom_path)
	return SSTable(dir_path, table_id)


def _merge_bitmap_values(_key: str, values: List[str]) -> str:
	merged = BitMap()
	for encoded in values:
		merged |= BitMap.deserialize(bitmap_from_str(encoded))
	return bitmap_to_str(merged.serialize())


def compact_sstables(dir_path: str, sstables: List[SSTable], new_table_id: int) -> Optional[SSTable]:
	if len(sstables) < 2:
		return None

	iters = [_IterSSTable(sst) for sst in sstables]
	merged = _merge_sorted_iters(iters, merge_values=_merge_bitmap_values)
	approx_count = sum(sst.count for sst in sstables)
	compacted = _write_compacted_sstable(dir_path, new_table_id, merged, approx_count)

	for sst in sstables:
		sst.close()
		for path in (sst.data_path, sst.index_path, sst.offsets_path, sst.bloom_path):
			if os.path.exists(path):
				os.remove(path)

	return compacted


def bitmap_to_str(data: bytes) -> str:
	return base64.b64encode(data).decode("ascii")


def bitmap_from_str(data: str) -> bytes:
	return base64.b64decode(data.encode("ascii"))
