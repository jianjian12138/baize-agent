"""Native Rust accelerator loader via stdlib ctypes with pure-Python fallback."""
from __future__ import annotations

import ctypes, math, os, re
from pathlib import Path

_DLL = None
_EXT = ".dll" if os.name == "nt" else (".dylib" if os.uname().sysname == "Darwin" else ".so")
_LIB = Path(__file__).resolve().parent / f"baize_native{_EXT}"
if _LIB.is_file():
    try:
        _DLL = ctypes.CDLL(str(_LIB))
        _DLL.baize_cosine_f32.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        _DLL.baize_cosine_f32.restype = ctypes.c_float
        _DLL.baize_batch_top_k_f32.argtypes = [
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_float),
        ]
        _DLL.baize_batch_top_k_f32.restype = ctypes.c_size_t
        _DLL.baize_hash_embed_f32.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        _DLL.baize_fast_grep.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_int32, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
        ]
        _DLL.baize_fast_grep.restype = ctypes.c_size_t
    except Exception:
        _DLL = None

def has_native() -> bool: return _DLL is not None

def hash_embed(text: str, dim: int = 128) -> list[float]:
    raw = text.encode("utf-8", errors="ignore")
    if _DLL is not None:
        buf = (ctypes.c_float * dim)()
        _DLL.baize_hash_embed_f32(raw, len(raw), buf, dim)
        return list(buf)
    vec = [0.0] * dim
    for tok in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", text.lower()):
        h = hash(tok)
        vec[h % dim] += 1.0 if (h & 1) == 0 else -1.0
    n = math.sqrt(sum(x * x for x in vec))
    return [x / n for x in vec] if n > 0 else vec

def cosine_f32(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n == 0: return 0.0
    if _DLL is not None:
        return float(_DLL.baize_cosine_f32((ctypes.c_float * n)(*a[:n]), (ctypes.c_float * n)(*b[:n]), n))
    dot = sum(a[i] * b[i] for i in range(n))
    na, nb = math.sqrt(sum(x * x for x in a[:n])), math.sqrt(sum(x * x for x in b[:n]))
    return dot / (na * nb) if na and nb else 0.0

def batch_top_k(query: list[float], matrix_flat: ctypes.Array, n_docs: int, dim: int, top_k: int) -> list[tuple[int, float]]:
    if _DLL is None or n_docs == 0: return []
    oi, os_ = (ctypes.c_int32 * top_k)(), (ctypes.c_float * top_k)()
    k = _DLL.baize_batch_top_k_f32((ctypes.c_float * dim)(*query[:dim]), matrix_flat, n_docs, dim, top_k, oi, os_)
    return [(int(oi[i]), float(os_[i])) for i in range(k)]

def native_grep(root: str | Path, needle: str, case_insensitive: bool = False, max_hits: int = 200) -> list[str] | None:
    if _DLL is None or not needle: return None
    rb, nb = str(root).encode("utf-8"), needle.encode("utf-8")
    out = ctypes.create_string_buffer(1024 * 1024)
    n = _DLL.baize_fast_grep(rb, len(rb), nb, len(nb), int(case_insensitive), max_hits, out, 1024 * 1024)
    return out.raw[:n].decode("utf-8", errors="replace").splitlines()
