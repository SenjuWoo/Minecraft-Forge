"""Read a spark `.sparkprofile` (SamplerData protobuf) without the spark mod or a protobuf dependency.

Field numbers follow spark-common/src/main/proto/spark/spark_sampler.proto (SamplerData, ThreadNode,
StackTraceNode). Both the nested node format and the flattened one (children_refs) are handled. Times are the
sampled milliseconds spark stores per node.
"""
from __future__ import annotations

import gzip
from pathlib import Path
import struct

MAX_PROFILE_BYTES = 256 * 1024 * 1024


def _varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        if c < 0x80:
            return r, i
        s += 7


def _fields(b: bytes):
    i, n = 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            v = b[i:i + 8]
            i += 8
        elif wt == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]
            i += ln
        elif wt == 5:
            v = b[i:i + 4]
            i += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wt}")
        yield fn, wt, v


def _doubles(wt: int, v) -> list[float]:
    if wt == 1:
        return list(struct.unpack("<d", v))
    return list(struct.unpack(f"<{len(v) // 8}d", v))


def _ints(wt: int, v) -> list[int]:
    if wt == 0:
        return [v]
    out, i = [], 0
    while i < len(v):
        x, i = _varint(v, i)
        out.append(x)
    return out


def _node(b: bytes) -> dict:
    node = {"cls": "", "m": "", "t": 0.0, "kids": [], "refs": []}
    for fn, wt, v in _fields(b):
        if fn == 1 and wt == 1:
            node["t"] += struct.unpack("<d", v)[0]
        elif fn == 2:
            node["kids"].append(_node(v))
        elif fn == 3:
            node["cls"] = v.decode("utf-8", "replace")
        elif fn == 4:
            node["m"] = v.decode("utf-8", "replace")
        elif fn == 8:
            node["t"] = node["t"] or sum(_doubles(wt, v))
        elif fn == 9:
            node["refs"] += _ints(wt, v)
    return node


def _thread(b: bytes) -> dict:
    th = {"name": "", "flat": [], "refs": []}
    for fn, wt, v in _fields(b):
        if fn == 1:
            th["name"] = v.decode("utf-8", "replace")
        elif fn == 3:
            th["flat"].append(_node(v))
        elif fn == 5:
            th["refs"] += _ints(wt, v)
    return th


def load(path: Path) -> dict:
    """{threads: [...], class_sources: {class: mod id}, meta: {start, end, interval, ticks}}."""
    path = Path(path)
    if path.stat().st_size > MAX_PROFILE_BYTES:
        raise ValueError(f"profile larger than {MAX_PROFILE_BYTES} bytes")
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    try:
        return _load(raw)
    except (IndexError, ValueError, struct.error, UnicodeError) as error:
        raise ValueError(f"not a readable spark profile ({type(error).__name__}: {error}): {path}") from None


def _load(raw: bytes) -> dict:
    threads, sources, meta = [], {}, {}
    for fn, wt, v in _fields(raw):
        if fn == 2:
            threads.append(_thread(v))
        elif fn == 3:
            k = val = ""
            for efn, _ewt, ev in _fields(v):
                if efn == 1:
                    k = ev.decode("utf-8", "replace")
                elif efn == 2:
                    val = ev.decode("utf-8", "replace")
            sources[k] = val
        elif fn == 1:
            for mfn, mwt, mv in _fields(v):
                if mwt == 0 and mfn in (2, 3, 11, 12):
                    meta[{2: "start", 3: "interval", 11: "end", 12: "ticks"}[mfn]] = mv
    return {"threads": threads, "class_sources": sources, "meta": meta}


def roots(th: dict) -> list[dict]:
    return [th["flat"][r] for r in th["refs"]] if th["refs"] else th["flat"]


def children(th: dict, node: dict) -> list[dict]:
    return [th["flat"][r] for r in node["refs"]] if node["refs"] else node["kids"]


def source_of(cls: str, sources: dict) -> str | None:
    return sources.get(cls) or sources.get(cls.split("$", 1)[0])


def frame(node: dict) -> str:
    return f"{node['cls'].rsplit('.', 1)[-1]}.{node['m']}"
