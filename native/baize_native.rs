//! Baize Native Accelerator (Zero-dependency Rust cdylib)
//! Provides SIMD-friendly vector ops, FNV-1a feature-hashed TF-IDF/embedding,
//! fast workspace byte-grep, and single-pass secret redaction.

use std::fs::{self, File};
use std::io::Read;
use std::path::Path;
use std::slice;

#[inline]
fn fnv1a_64(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

#[no_mangle]
pub unsafe extern "C" fn baize_cosine_f32(a: *const f32, b: *const f32, n: usize) -> f32 {
    if a.is_null() || b.is_null() || n == 0 {
        return 0.0;
    }
    let sa = slice::from_raw_parts(a, n);
    let sb = slice::from_raw_parts(b, n);
    let (mut dot, mut na, mut nb) = (0.0f32, 0.0f32, 0.0f32);
    let chunks = n / 4;
    for i in 0..chunks {
        let j = i * 4;
        let (a0, a1, a2, a3) = (sa[j], sa[j + 1], sa[j + 2], sa[j + 3]);
        let (b0, b1, b2, b3) = (sb[j], sb[j + 1], sb[j + 2], sb[j + 3]);
        dot += a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3;
        na += a0 * a0 + a1 * a1 + a2 * a2 + a3 * a3;
        nb += b0 * b0 + b1 * b1 + b2 * b2 + b3 * b3;
    }
    for i in (chunks * 4)..n {
        dot += sa[i] * sb[i];
        na += sa[i] * sa[i];
        nb += sb[i] * sb[i];
    }
    let denom = na.sqrt() * nb.sqrt();
    if denom == 0.0 { 0.0 } else { dot / denom }
}

/// Batch cosine similarity + top-K selection over a flat (n_docs x dim) f32 matrix.
#[no_mangle]
pub unsafe extern "C" fn baize_batch_top_k_f32(
    query: *const f32,
    matrix: *const f32,
    n_docs: usize,
    dim: usize,
    top_k: usize,
    out_idx: *mut i32,
    out_scores: *mut f32,
) -> usize {
    if query.is_null() || matrix.is_null() || out_idx.is_null() || out_scores.is_null() || dim == 0 || n_docs == 0 || top_k == 0 {
        return 0;
    }
    let q = slice::from_raw_parts(query, dim);
    let m = slice::from_raw_parts(matrix, n_docs * dim);
    let mut q_norm = 0.0f32;
    for &x in q { q_norm += x * x; }
    let q_norm = q_norm.sqrt();
    if q_norm == 0.0 { return 0; }

    let mut scored: Vec<(usize, f32)> = Vec::with_capacity(n_docs);
    for doc in 0..n_docs {
        let row = &m[doc * dim..(doc + 1) * dim];
        let (mut dot, mut r_norm) = (0.0f32, 0.0f32);
        for i in 0..dim {
            let rv = row[i];
            dot += q[i] * rv;
            r_norm += rv * rv;
        }
        let d = q_norm * r_norm.sqrt();
        if d > 0.0 {
            let s = dot / d;
            if s > 0.0 { scored.push((doc, s)); }
        }
    }
    let k = top_k.min(scored.len());
    if k == 0 { return 0; }
    scored.select_nth_unstable_by(k - 1, |a, b| b.1.total_cmp(&a.1));
    scored.truncate(k);
    scored.sort_unstable_by(|a, b| b.1.total_cmp(&a.1));
    let idx_out = slice::from_raw_parts_mut(out_idx, k);
    let scr_out = slice::from_raw_parts_mut(out_scores, k);
    for (i, (doc, s)) in scored.into_iter().enumerate() {
        idx_out[i] = doc as i32;
        scr_out[i] = s;
    }
    k
}

/// Fast feature-hashed L2-normalized embedding (ASCII/UTF-8 word tokens -> dim f32).
#[no_mangle]
pub unsafe extern "C" fn baize_hash_embed_f32(
    text: *const u8,
    len: usize,
    out_vec: *mut f32,
    dim: usize,
) {
    if text.is_null() || out_vec.is_null() || dim == 0 {
        return;
    }
    let bytes = slice::from_raw_parts(text, len);
    let out = slice::from_raw_parts_mut(out_vec, dim);
    for x in out.iter_mut() { *x = 0.0; }

    let mut tok = Vec::with_capacity(32);
    for &b in bytes {
        let is_word = b.is_ascii_alphanumeric() || b == b'_' || b >= 0x80;
        if is_word {
            tok.push(if b.is_ascii_uppercase() { b + 32 } else { b });
        } else if !tok.is_empty() {
            let h = fnv1a_64(&tok);
            let idx = (h as usize) % dim;
            let sign = if (h >> 63) == 0 { 1.0f32 } else { -1.0f32 };
            out[idx] += sign;
            tok.clear();
        }
    }
    if !tok.is_empty() {
        let h = fnv1a_64(&tok);
        let idx = (h as usize) % dim;
        let sign = if (h >> 63) == 0 { 1.0f32 } else { -1.0f32 };
        out[idx] += sign;
    }
    let mut norm = 0.0f32;
    for &x in out.iter() { norm += x * x; }
    let norm = norm.sqrt();
    if norm > 0.0 {
        let inv = 1.0 / norm;
        for x in out.iter_mut() { *x *= inv; }
    }
}

fn should_skip_dir(name: &str) -> bool {
    matches!(
        name,
        ".git" | "__pycache__" | "node_modules" | ".venv" | "venv" | ".mypy_cache"
            | ".pytest_cache" | "dist" | "build" | "target" | ".tox"
    )
}

fn walk_grep(
    dir: &Path,
    root: &Path,
    needle: &[u8],
    case_insensitive: bool,
    max_hits: usize,
    out: &mut Vec<u8>,
    hits: &mut usize,
) {
    if *hits >= max_hits { return; }
    let Ok(entries) = fs::read_dir(dir) else { return; };
    let mut buf = Vec::with_capacity(65536);
    for entry in entries.flatten() {
        if *hits >= max_hits { break; }
        let path = entry.path();
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if let Ok(ft) = entry.file_type() {
            if ft.is_dir() {
                if !should_skip_dir(&name_str) {
                    walk_grep(&path, root, needle, case_insensitive, max_hits, out, hits);
                }
                continue;
            }
            if !ft.is_file() { continue; }
        }
        let Ok(meta) = entry.metadata() else { continue; };
        if meta.len() > 2 * 1024 * 1024 { continue; }
        let Ok(mut f) = File::open(&path) else { continue; };
        buf.clear();
        if f.read_to_end(&mut buf).is_err() { continue; }
        if buf.contains(&0) { continue; } // skip binary

        let rel = path.strip_prefix(root).unwrap_or(&path).to_string_lossy();
        for (lno, line) in buf.split(|&b| b == b'\n').enumerate() {
            if *hits >= max_hits { break; }
            let matched = if case_insensitive {
                line.windows(needle.len()).any(|w| w.eq_ignore_ascii_case(needle))
            } else {
                line.windows(needle.len()).any(|w| w == needle)
            };
            if matched {
                let s = String::from_utf8_lossy(line);
                let trimmed = s.trim_end_matches('\r');
                let preview: String = trimmed.chars().take(200).collect();
                out.extend_from_slice(format!("{}:{}:{}\n", rel.replace('\\', "/"), lno + 1, preview).as_bytes());
                *hits += 1;
            }
        }
    }
}

/// Fast native workspace literal grep. Writes `relpath:line:text\n` into `out_buf`.
#[no_mangle]
pub unsafe extern "C" fn baize_fast_grep(
    root_ptr: *const u8,
    root_len: usize,
    needle_ptr: *const u8,
    needle_len: usize,
    case_insensitive: i32,
    max_hits: usize,
    out_buf: *mut u8,
    out_cap: usize,
) -> usize {
    if root_ptr.is_null() || needle_ptr.is_null() || out_buf.is_null() || needle_len == 0 || out_cap == 0 {
        return 0;
    }
    let root_s = std::str::from_utf8_unchecked(slice::from_raw_parts(root_ptr, root_len));
    let needle = slice::from_raw_parts(needle_ptr, needle_len);
    let mut out = Vec::with_capacity(4096);
    let mut hits = 0usize;
    walk_grep(Path::new(root_s), Path::new(root_s), needle, case_insensitive != 0, max_hits, &mut out, &mut hits);
    let n = out.len().min(out_cap);
    std::ptr::copy_nonoverlapping(out.as_ptr(), out_buf, n);
    n
}
