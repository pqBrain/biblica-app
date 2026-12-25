# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy>=1.26",
#   "sqlite-vec>=0.1.6",
#   "torch>=2.3",
#   "transformers>=4.44",
# ]
# ///
"""Semantic index over the markdown library (P6.0c, decision 0024).

    uv run tools/semsearch.py index library/…/*.md [--book-id ID …] [--all]   # chunk + embed
    uv run tools/semsearch.py search "the call of the first disciples" -k 20 \
        [--gospel Mark] [--lang it] [--author Marcus] [--year 1980-2000] [--genre Fathers]
        [--mode semantic|rg|bm25|hybrid|rerank] [--lex fts5|rg]
    uv run tools/semsearch.py fts-index [--db build/index/semsearch.sqlite]   # P6.3 FTS5 + P7.3 lemmas
    uv run tools/semsearch.py eval [-k 10] [--questions feedback/rag-eval/questions.draft.jsonl]
    uv run tools/semsearch.py chunks FILE.md          # print the chunks of one file (no model)
    uv run tools/semsearch.py verify                  # every word of the library is in the index (no model)
    uv run tools/semsearch.py stats                   # index size, chunks, token spread
    uv run tools/semsearch.py precision -n 96         # MPS fp16 vs CPU fp32 on indexed chunks

Chunks: 300–600 estimated tokens (tools/chunk.py `est_tokens`), cut only at paragraph and
page-marker boundaries of a `library/**/*.md` file, preferring a cut before a heading. A
paragraph over the maximum is split at line ends. `check_chunks` compares the words of the file and
of its chunks after every cut and stops on a difference. Running headers, `toc` and `index` blocks are
left out; every other paragraph lands in one chunk. Each chunk keeps its file, line range, the
pdf and printed pages it touches (from `<!-- p. X | pdf Y -->`) and the front-matter fields
gospel, lang, author, year, book_id, pipeline.

Embeddings: BAAI/bge-m3 (MIT licence, revision pinned in MODEL_REV), dense CLS vector,
L2-normalised, 1024 dims; text = "Author, Title (year)" line + chunk text; a text longer than
the model reads (MAX_LEN) is embedded in windows and averaged (`embed_windows`). Device `auto` =
MPS fp16 (checked against CPU fp32 with `precision`), else CPU fp32. CPU threads are capped
(`--threads`, default 2) because P5 shares the machine.

Store: one SQLite file `build/index/semsearch.sqlite` with chunk rows and per-file state in
plain tables; the vectors in `<index>.vecq.sqlite` (fp16 and 1-bit copies, P6.4c). P8.31
(decision 0144): the fp16 copy is the vectors' source of truth; the float32 sqlite-vec table
`vec` (`vec0`, cosine) of older indexes is still read and written when present, and
`strip-vec` makes a copy without it. Incremental: a file whose `input_hash`
(front matter; file sha256 when absent) is unchanged is skipped; a changed file is re-chunked
and only chunks whose text hash is new are embedded; files no longer on disk lose their chunks
(only with --all, or --prune).

rg mode (P6.0f): the query becomes terms (Bible references via libsearch `ref_regex`, Greek
words via `greek_regex`, quoted phrases, content words). Words found in more than 2% of the
chunks (estimated on a 4,000-chunk sample) are not searched; they only re-rank the best chunks.
Each term is one rg call (four at a time, two threads each, at most 300 lines per file); a chunk
scores the idf of each term it holds. A Vietnamese query (or one whose language differs from the
language filter) searches only references, Greek and Latin-script names.

Hybrid (P6.0f, decision 0031): semantic alone for a foreign query; else weighted RRF (k = 60) of
rg (weight 1 with a reference, phrase or Greek term, 0.5 with words only) and semantic; when the
query names an author or a title of the library, a semantic search inside those books is fused in.

Latency (P6.0h): in hybrid the rg side (rg processes, then lines to chunks on its own read-only
SQLite connection) runs in a thread while the query is encoded and the KNN runs; the ranking is
identical to the serial order (`eval --serial`).

Fast KNN (P6.4c, decision 0066): `vecq-index` (also run by `fts-index`) writes
`<index>.vecq.sqlite`, a 1-bit and an fp16 copy of the vectors; a query takes the 4,000 nearest
chunks by Hamming distance (in memory) and ranks them by fp16 cosine: 20-45 ms instead of
0.5 s, same rankings within noise. Missing or stale file: the exact vec0 KNN (one warning);
without the float32 table (P8.31), the exact fp16 KNN over the file's rows, or an error when
there is no file. BIBLICA_KNN=exact turns the binary step off.

Query router (P6.3b, decision 0065): the hybrid's fusion knobs depend on the query's class
(`route`, `ROUTER`); `--no-router` gives the fusion below.

FTS5 lexical side (P6.3; the default since P6.3c, decision 0038): the hybrid's lexical side is
SQLite FTS5 bm25 over the accent-folded chunk text (`fts_fold`); the terms are the ones rg gets
(`lexical_plan`, common words left out); a query with a Bible reference also runs the rg side
and RRF-fuses it with the bm25 list (P6.0k `hyb_bm25_rare`). `--lex rg` (or `lex="rg"`) keeps
the rg-only side of decision 0031. The table is a separate file `<index>.fts5.sqlite` built by
`fts-index` (about 85-100 s, 361 MB). Since P6.3d (decision 0079) it has a second column `head`
per chunk, the book line "Author, Title (year)" and the last two headings above the chunk, so
bm25 finds a chunk by its book's author or title or its section heading; `--no-head` builds the
body-only table of before, which is still read. When it is missing or stale (the index changed since the
build) the search warns once on stderr and runs rg instead; it never fails. Rebuild it after
every re-index. Greek lemmas (P7.3, `tools/lemmas.py`): `fts-index` also writes
`<index>.lemmas.sqlite`, and a Greek or Hebrew query word is expanded to every corpus form of its
lemma (`--no-lemma` / `lemma=False` turns it off). Query vectors sit in a small LRU cache on the embedder. `run_search(timing={})`
fills seconds per stage; `eval --repeat N` reports p50 / p95 per stage.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import libsearch as LS  # noqa: E402
from oscompat import chunk_counts, pick_device, ro_uri, torch_threads  # noqa: E402
from chunk import est_tokens  # noqa: E402

CHUNKER = "md-1"
MODEL = "BAAI/bge-m3"
MODEL_REV = "5617a9f61b028005a4858fdac845db406aefb181"
DIM = 1024
TMIN, TMAX = 300, 600
MAX_LEN = 1024                      # model tokens; a 600-estimate chunk is 500–900 real tokens
DEFAULT_DB = ROOT / "build" / "index" / "semsearch.sqlite"
QUESTIONS = ROOT / "feedback" / "rag-eval" / "questions.draft.jsonl"
SKIP_TYPES = {"running_header", "toc", "index", "page_number"}
TYPE_RE = re.compile(r"^<!-- ([a-z_]+)\b.*-->$")
RRF_K = 60


# ---------------------------------------------------------------- chunks

@dataclass
class Para:
    start: int                      # 1-based line numbers, inclusive
    end: int
    lines: list[str]
    pdf: int | None
    printed: str | None
    pages: list[tuple[int, str | None]]   # (pdf, printed) of every page the paragraph touches
    heading: bool = False

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def tokens(self) -> int:
        return est_tokens(self.text)


@dataclass
class Chunk:
    line_start: int
    line_end: int
    text: str
    pages: list[tuple[int, str | None]] = field(default_factory=list)
    tokens: int = 0


def read_front(lines: list[str]) -> tuple[dict, int]:
    """(front matter, index of the first body line)."""
    if not lines or lines[0] != "---":
        return {}, 0
    meta = {}
    for i in range(1, len(lines)):
        if lines[i] == "---":
            return meta, i + 1
        k, _, v = lines[i].partition(": ")
        try:
            meta[k] = json.loads(v)
        except ValueError:
            meta[k] = v
    return meta, 0


def paragraphs(lines: list[str], body: int) -> list[Para]:
    """Paragraphs of the body: blank lines, page markers and block-type comments end one."""
    out: list[Para] = []
    pdf, printed = None, None
    cur: Para | None = None
    ptype = None

    def close():
        nonlocal cur
        if cur and cur.lines:
            if ptype not in SKIP_TYPES:
                out.append(cur)
        cur = None

    for i in range(body, len(lines)):
        ln = lines[i]
        no = i + 1
        if ln.startswith("<!-- p."):
            m = LS.MARKER_RE.match(ln)
            if m:
                pdf, printed = int(m.group(2)), (m.group(1) or None)
                if cur:                       # paragraph runs over the page break: keep it
                    cur.pages.append((pdf, printed))   # whole, note the new page
                continue
        if ln.startswith("<!--") and ln.endswith("-->"):
            close()
            tm = TYPE_RE.match(ln)
            ptype = tm.group(1) if tm and not tm.group(1).startswith("half") else None
            if ptype == "running_header":
                ptype = None                   # the header text is inside the comment
            continue
        if not ln.strip():
            close()
            ptype = None
            continue
        if cur is None:
            cur = Para(no, no, [], pdf, printed, [(pdf, printed)] if pdf else [],
                       heading=ln.startswith("#"))
        cur.lines.append(ln.replace("\\<!--", "<!--"))
        cur.end = no
    close()
    # a paragraph that spans a page marker but only had blank text after it is fine; drop
    # pages added by trailing markers inside the paragraph range only
    return out


def split_long(p: Para, tmax: int = TMAX) -> list[Para]:
    """A paragraph over the maximum, split at line ends (a line over the maximum stays whole)."""
    if p.tokens <= tmax or len(p.lines) == 1:
        return [p]
    out, buf, start, tok = [], [], p.start, 0
    for k, ln in enumerate(p.lines):
        t = est_tokens(ln)
        if buf and tok + t > tmax:
            out.append(Para(start, start + len(buf) - 1, buf, p.pdf, p.printed, list(p.pages)))
            start, buf, tok = start + len(buf), [], 0
        buf.append(ln)
        tok += t
    if buf:
        out.append(Para(start, start + len(buf) - 1, buf, p.pdf, p.printed, list(p.pages)))
    return out


def pack(paras: list[Para], tmin: int = TMIN, tmax: int = TMAX) -> list[list[Para]]:
    units = [u for p in paras for u in split_long(p, tmax)]
    groups: list[list[Para]] = []
    cur: list[Para] = []
    tok = 0
    for u in units:
        t = u.tokens
        if cur and (tok + t > tmax or (u.heading and tok >= tmin)):
            carry = []
            while len(cur) > 1 and cur[-1].heading:      # a heading opens the next chunk
                carry.insert(0, cur.pop())
            groups.append(cur)
            cur = carry
            tok = sum(x.tokens for x in cur)
        cur.append(u)
        tok += t
    if cur:
        groups.append(cur)
    # merge a short chunk into a neighbour when the pair still fits
    merged: list[list[Para]] = []
    for g in groups:
        gt = sum(x.tokens for x in g)
        if merged:
            pt = sum(x.tokens for x in merged[-1])
            if (gt < tmin or pt < tmin) and pt + gt <= tmax:
                merged[-1] = merged[-1] + g
                continue
        merged.append(g)
    return merged


class LostText(RuntimeError):
    """A chunker or index invariant broke: words of a book are missing, repeated or out of order."""


def indexed_words(lines: list[str], body: int) -> list[str]:
    """The words of a library file that the index must hold, in reading order: everything but
    comments and the `toc` and `index` blocks. A plain scan, written apart from `paragraphs`, so
    that it can check it."""
    out: list[str] = []
    skip = False
    for ln in lines[body:]:
        if ln.startswith("<!--") and ln.endswith("-->"):
            if not LS.MARKER_RE.match(ln):
                m = TYPE_RE.match(ln)
                skip = bool(m) and m.group(1) in SKIP_TYPES and m.group(1) != "running_header"
        elif not ln.strip():
            skip = False
        elif not skip:
            out += ln.replace("\\<!--", "<!--").split()
    return out


def words_differ(want: list[str], got: list[str]) -> str | None:
    """None when both word lists are the same, else where they part (for an error message)."""
    if want == got:
        return None
    i = next((k for k, (a, b) in enumerate(zip(want, got)) if a != b), min(len(want), len(got)))
    return (f"{len(want)} words in the file, {len(got)} in its chunks; they part at word {i + 1}: "
            f"file {' '.join(want[i:i + 6])!r}, chunks {' '.join(got[i:i + 6])!r}")


def check_chunks(lines: list[str], body: int, chunks: list[Chunk]) -> None:
    """Every word of the file is in exactly one chunk and the chunks are in reading order, else
    LostText (a wrong chunker must stop the run, not index a book with a hole)."""
    bad = words_differ(indexed_words(lines, body), [w for c in chunks for w in c.text.split()])
    if bad:
        raise LostText(bad)
    for a, b in zip(chunks, chunks[1:]):
        if b.line_start <= a.line_end:
            raise LostText(f"chunk lines {b.line_start}-{b.line_end} do not follow {a.line_start}-{a.line_end}")


def chunk_lines(lines: list[str], tmin: int = TMIN, tmax: int = TMAX) -> tuple[dict, list[Chunk]]:
    meta, body = read_front(lines)
    out = []
    for g in pack(paragraphs(lines, body), tmin, tmax):
        pages: list[tuple[int, str | None]] = []
        for p in g:
            for pg in p.pages:
                if pg not in pages:
                    pages.append(pg)
        text = "\n\n".join(p.text for p in g)
        out.append(Chunk(g[0].start, g[-1].end, text, pages, est_tokens(text)))
    check_chunks(lines, body, out)
    return meta, out


def chunk_file(path: Path, tmin: int = TMIN, tmax: int = TMAX) -> tuple[dict, list[Chunk]]:
    return chunk_lines(path.read_text(encoding="utf-8").split("\n"), tmin, tmax)


def header(meta: dict) -> str:
    au = "; ".join(meta.get("author") or meta.get("editor") or []) or "[anon.]"
    return f"{au}, {meta.get('title') or ''} ({meta.get('year') or 'n.d.'})"


def embed_text(meta: dict, c: Chunk) -> str:
    return header(meta) + "\n" + c.text


def text_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:20]


VEC_CACHE = ROOT / "build" / "index" / "vec-cache.sqlite"


def vec_cache_path() -> Path | None:
    """P5.8: vectors embedded elsewhere (a Colab GPU, `tools/offload/colab_embed.py`), keyed by
    the full sha256 of the embed text and the model tag. BIBLICA_VEC_CACHE names another file,
    or `off`. None when there is no cache file."""
    v = os.environ.get("BIBLICA_VEC_CACHE", "")
    if v.lower() == "off":
        return None
    p = Path(v).expanduser() if v else VEC_CACHE
    return p if p.exists() else None


def cached_vectors(texts: list[str], tag: str, path: Path | None = None) -> dict[int, bytes]:
    """{position in `texts`: float32 vector bytes} for the texts the cache holds under `tag`."""
    path = path or vec_cache_path()
    if path is None or not texts:
        return {}
    out = {}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for i, t in enumerate(texts):
            row = con.execute("select vec from vecs where key = ? and model = ?",
                              (hashlib.sha256(t.encode("utf-8")).hexdigest(), tag)).fetchone()
            if row and len(row[0]) == DIM * 4:
                out[i] = row[0]
    finally:
        con.close()
    return out


def file_key(path: Path, meta: dict) -> str:
    h = meta.get("input_hash")
    if h:
        return f"{CHUNKER}:{h}"
    return f"{CHUNKER}:sha:{hashlib.sha256(path.read_bytes()).hexdigest()[:20]}"


# ---------------------------------------------------------------- model

def limit_threads(n: int) -> None:
    for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
              "VECLIB_MAXIMUM_THREADS", "RAYON_NUM_THREADS"):
        os.environ[k] = str(n)
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ.setdefault("HF_HUB_OFFLINE", "1")      # the model is cached; never call out


def embed_windows(text: str, count, cap: int = MAX_LEN) -> list[str]:
    """The pieces of an embed text (book line, then the chunk) that the model reads one by one,
    each at most `cap` model tokens by `count(text)`. The model stops reading at MAX_LEN, so a
    paragraph printed as one long line (DOCX, imported texts) had only its start in its vector.
    A text that fits is returned as it is; else it is cut between words into parts of about the
    same length, each after the book line. Joined, the parts hold every word of the text."""
    if len(text) <= cap - 2 or (n := count(text)) <= cap:        # a token is at least one character
        return [text]
    head, _, body = text.partition("\n")
    if not body or count(head) > cap // 4:                       # no book line, or a very long one
        head, body = "", text
    words = re.findall(r"\S+\s*", body)
    k = min(len(words), max(2, math.ceil(n / (cap * 0.9))))
    out: list[str] = []
    for i in range(k):
        run = words[i * len(words) // k:(i + 1) * len(words) // k]
        piece = (head + "\n" if head else "") + "".join(run).rstrip()
        # one part can hold the dense words (Greek, numbers): cut it again. A single word stays.
        out += [piece] if len(run) < 2 else embed_windows(piece, count, cap)
    return out


class Embedder:
    def __init__(self, device: str = "auto", fp16: bool | None = None, threads: int = 2):
        limit_threads(threads)
        import torch
        from transformers import AutoModel, AutoTokenizer
        torch.set_num_threads(threads)
        try:
            torch.set_num_interop_threads(1)
        except RuntimeError:
            pass
        if device == "auto":
            device, gpu = pick_device(torch)
        else:
            gpu = device in ("mps", "cuda")
        if fp16 is None:
            fp16 = gpu                     # fp16 on MPS or CUDA, fp32 on the CPU
        self.torch, self.device, self.fp16 = torch, device, fp16
        self.tok = AutoTokenizer.from_pretrained(MODEL, revision=MODEL_REV)
        m = AutoModel.from_pretrained(MODEL, revision=MODEL_REV)
        m = m.half() if fp16 else m.float()
        self.model = m.to(device).eval()
        self.dtype = "fp16" if fp16 else "fp32"

    @property
    def tag(self) -> str:
        return f"{MODEL}@{MODEL_REV[:8]}"

    def encode(self, texts: list[str], batch: int = 8):
        """One unit vector per text. A text longer than the model reads (MAX_LEN) gets the
        normalised mean of its windows' vectors, so no part of it is left out."""
        import numpy as np
        wins = [embed_windows(t, lambda x: self.n_tokens([x])[0]) for t in texts]
        flat = self._encode([w for ws in wins for w in ws], batch)
        if len(flat) == len(texts):
            return flat
        out, at = np.zeros((len(texts), DIM), dtype=np.float32), 0
        for i, ws in enumerate(wins):
            v = flat[at:at + len(ws)]
            at += len(ws)
            out[i] = v[0] if len(ws) == 1 else v.mean(axis=0) / (np.linalg.norm(v.mean(axis=0)) or 1)
        return out

    def _encode(self, texts: list[str], batch: int = 8):
        import numpy as np
        torch = self.torch
        order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        with torch.inference_mode():
            for s in range(0, len(order), batch):
                idx = order[s:s + batch]
                enc = self.tok([texts[i] for i in idx], padding=True, truncation=True,
                               max_length=MAX_LEN, return_tensors="pt").to(self.device)
                h = self.model(**enc).last_hidden_state[:, 0].float()
                h = torch.nn.functional.normalize(h, dim=-1)
                out[idx] = h.cpu().numpy()
        return out

    def n_tokens(self, texts: list[str]) -> list[int]:
        return [len(x) for x in self.tok(texts, add_special_tokens=True)["input_ids"]]


class LazyEmbedder:
    """Loads the model on the first `encode` (an incremental rerun with nothing new never
    loads it). `tag` and `dtype` are known without loading, for `check_model`."""
    tag = f"{MODEL}@{MODEL_REV[:8]}"

    def __init__(self, device: str = "auto", fp16: bool | None = None, threads: int = 2):
        limit_threads(threads)
        if device == "auto":
            import torch
            device, _ = pick_device(torch)
        self.device, self.args = device, (device, fp16, threads)
        self.dtype = "fp16" if (fp16 if fp16 is not None else device in ("mps", "cuda")) else "fp32"
        self._e: Embedder | None = None

    def encode(self, texts: list[str], batch: int = 8):
        if self._e is None:
            self._e = Embedder(*self.args)
        return self._e.encode(texts, batch)


# P6.0g: cross-encoder reranker, opt-in (mode "rerank"); decision 0032.
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"                      # Apache-2.0
RERANK_REV = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
RERANK_LEN = 512                   # question + chunk tokens; longer chunks are cut
RERANK_DEPTH = 30                  # fused chunks re-scored
RERANK_HEAD = False                # P6.3d: the chunk's head (book line, headings) before its text


class Reranker:
    """bge-reranker-v2-m3, loaded on the first `score` (MPS fp16, else CPU fp32)."""

    def __init__(self, device: str = "auto", threads: int = 2):
        self.device, self.threads, self._m = device, threads, None

    def _load(self):
        limit_threads(self.threads)
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        dev = self.device
        if dev == "auto":
            dev, _ = pick_device(torch)
        self.torch, self.device = torch, dev
        self.tok = AutoTokenizer.from_pretrained(RERANK_MODEL, revision=RERANK_REV)
        m = AutoModelForSequenceClassification.from_pretrained(RERANK_MODEL, revision=RERANK_REV)
        self._m = (m.half() if dev in ("mps", "cuda") else m.float()).to(dev).eval()

    def score(self, query: str, texts: list[str], batch: int = 16) -> list[float]:
        if self._m is None:
            self._load()
        out: list[float] = []
        with self.torch.inference_mode():
            for i in range(0, len(texts), batch):
                part = texts[i:i + batch]
                enc = self.tok([query] * len(part), part, padding=True, truncation="only_second",
                               max_length=RERANK_LEN, return_tensors="pt").to(self.device)
                out += self._m(**enc).logits.view(-1).float().cpu().tolist()
        return out


_RERANKER: Reranker | None = None


def default_reranker() -> Reranker:
    global _RERANKER
    if _RERANKER is None:
        _RERANKER = Reranker(threads=torch_threads())
    return _RERANKER


def rerank(con, reranker, query: str, ranked: list[tuple[int, float]], depth: int = RERANK_DEPTH,
           use_head: bool | None = None) -> list[tuple[int, float]]:
    """Re-order the first `depth` chunks by RRF (k = 60) of their fused rank and their
    reranker rank (the reranker alone did worse than the blend); the rest keep their order.
    `use_head` (None = RERANK_HEAD, P6.3d): the reranker reads each chunk's stored head first."""
    head, tail = ranked[:depth], ranked[depth:]
    if len(head) < 2:
        return ranked
    ph = ",".join("?" * len(head))
    text = dict(con.execute(f"select id, text from chunks where id in ({ph})", [c for c, _ in head]))
    hd = heads_for(con, [c for c, _ in head]) if (RERANK_HEAD if use_head is None else use_head) else {}
    sc = reranker.score(query, [(hd[c] + "\n\n" if c in hd else "") + text.get(c, "") for c, _ in head])
    by_rr = sorted(range(len(head)), key=lambda j: (-sc[j], j))
    rk = {j: r for r, j in enumerate(by_rr, 1)}
    fused = {j: 1.0 / (RRF_K + j + 1) + 1.0 / (RRF_K + rk[j]) for j in range(len(head))}
    order = sorted(range(len(head)), key=lambda j: (-fused[j], j))
    return [(head[j][0], fused[j]) for j in order] + tail


# ---------------------------------------------------------------- store

SCHEMA = """
create table if not exists meta(k text primary key, v text);
create table if not exists files(
  path text primary key, book_id text, key text, n_chunks int, indexed_at text,
  gospel text, lang text, author text, year text, pipeline text);
create table if not exists chunks(
  id integer primary key, path text, line_start int, line_end int,
  pdf_start int, pdf_end int, printed_start text, printed_end text, pages text,
  tokens int, hash text, book_id text, gospel text, lang text, author text, year text,
  pipeline text, text text);
create index if not exists chunks_path on chunks(path);
create index if not exists chunks_hash on chunks(hash);
create index if not exists chunks_span on chunks(path, line_start, line_end);
"""


def connect(db: Path, f32: bool = False) -> sqlite3.Connection:
    """The index, its tables created when missing. P8.31 (decision 0144): a new index gets no
    float32 `vec` table (`f32=True` asks for one, as before); its vectors live in the fp16 and
    bit copies of the `.vecq` side file. An index that has `vec` keeps it and keeps filling it."""
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("pragma page_size=16384")    # P8.53: for a new file only; 4 KB pages waste a quarter
    try:
        import sqlite_vec
        con.enable_load_extension(True)
        sqlite_vec.load(con)
        con.enable_load_extension(False)
    except (ImportError, AttributeError, sqlite3.Error):
        if f32 or has_f32(con):
            raise
    con.executescript(SCHEMA)
    if f32:
        con.execute(f"create virtual table if not exists vec using vec0("
                    f"embedding float[{DIM}] distance_metric=cosine)")
    return con


class NoVectors(RuntimeError):
    """The index has neither a float32 `vec` table nor a usable `.vecq` side file."""


def has_f32(con, schema: str = "main") -> bool:
    """True when the index still has the float32 sqlite-vec table `vec` (before P8.31)."""
    return con.execute(f"select 1 from {schema}.sqlite_master where name = 'vec'").fetchone() is not None


LIB_ROOT_HOOK = None                # biblica_mcp sets it: the root of its current data state


def data_root() -> Path:
    """The folder that holds `library/` (the index stores `library/<sub>/<file>.md`): the
    hook's answer (the web server's data state, P8.5a), else BIBLICA_DATA (a data folder
    outside the checkout, e.g. on Windows), else the parent of BIBLICA_LIBRARY when that
    folder is named `library`, else the checkout."""
    if LIB_ROOT_HOOK is not None:
        r = LIB_ROOT_HOOK()
        if r is not None:
            return r
    v = os.environ.get("BIBLICA_DATA")
    if v:
        return Path(v).expanduser()
    lib = os.environ.get("BIBLICA_LIBRARY")
    if lib and Path(lib).name == "library":
        return Path(lib).expanduser().parent
    return ROOT


def rel(path: Path, root: Path | None = None) -> str:
    """Path relative to `root` (default: the checkout), `library/…` with forward slashes on
    every OS, as stored in the index, without following the library symlink; absolute (with
    forward slashes) when outside it."""
    p = Path(os.path.abspath(path))
    try:
        return p.relative_to(os.path.abspath(root or ROOT)).as_posix()
    except ValueError:
        return p.as_posix()


_INDEX_PATH: dict[tuple, str] = {}


def index_rel(con, rel_path: str) -> str:
    """`rel_path` as the index writes it, which can differ in letter case (LS.path_key)."""
    if con.execute("select 1 from chunks where path = ?", (rel_path,)).fetchone():
        return rel_path
    k = LS.path_key(rel_path)
    return next((p for (p,) in con.execute("select distinct path from chunks") if LS.path_key(p) == k), rel_path)


def index_path(con, path: Path, key: tuple | None = None) -> str:
    """The `files.path` of the index for a library file found by rg: relative to the data
    root (P8.5a: a data folder outside the checkout), to the checkout, or absolute, whichever
    the index holds (cached per index)."""
    key = (key or chunk_sample(con)["key"], str(path))
    if key not in _INDEX_PATH:
        cands = list(dict.fromkeys((rel(path, data_root()), rel(path), Path(os.path.abspath(path)).as_posix(),
                                    str(path))))
        found = next((c for c in cands if con.execute("select 1 from files where path = ?", (c,)).fetchone()),
                     None) or index_rel(con, cands[0])
        _INDEX_PATH[key] = found
    return _INDEX_PATH[key]


def check_model(con, emb: "Embedder") -> None:
    have = dict(con.execute("select k, v from meta"))
    want = {"model": emb.tag, "dtype": emb.dtype, "chunker": CHUNKER}
    if not have.get("model"):
        con.executemany("insert or replace into meta values (?, ?)", want.items())
        con.commit()
        return
    bad = {k: (have.get(k), v) for k, v in want.items() if have.get(k) != v}
    if bad:
        raise SystemExit(f"index was built with {bad}; use --db for a new index or delete it")


def _log(msg: str) -> None:
    print(msg, flush=True)


def index_files(con, files: list[Path], emb: "Embedder", batch: int = 8, log=_log,
                rel_of=None, reembed_over: int | None = None) -> dict:
    """Chunk and embed `files`; returns counts and timings. `rel_of(path)` gives the path
    stored in the index when the file is read from elsewhere (P8.21: a book package's library
    file, written to a staging folder before it goes live); default `rel(path)`.
    `reembed_over`: also redo unchanged files that hold a chunk of more estimated tokens than
    this, and embed those chunks anew instead of reusing a vector (vectors made before
    `embed_windows` cover only the first MAX_LEN tokens of a chunk)."""
    import numpy as np
    st = {"files": 0, "skipped": 0, "chunks": 0, "embedded": 0, "reused": 0, "dropped": 0,
          "embed_s": 0.0, "chunk_s": 0.0}
    known = dict(con.execute("select path, key from files"))
    vq = vq_attach(con)                 # P8.31: the fp16 + bit copies, kept in step
    f32 = has_f32(con)                  # an index from before P8.31 keeps its float32 table too
    for path in files:
        r = rel_of(path) if rel_of else rel(path)
        redo = set() if reembed_over is None else {
            h for (h,) in con.execute("select hash from chunks where path = ? and tokens > ?", (r, reembed_over))}
        if known.get(r) == file_key(path, LS.front(path)) and not redo:
            st["skipped"] += 1
            continue
        t0 = time.perf_counter()
        meta, chunks = chunk_file(path)
        key = file_key(path, meta)
        st["chunk_s"] += time.perf_counter() - t0
        old = {}
        for cid, h in con.execute("select id, hash from chunks where path = ?", (r,)):
            old.setdefault(h, []).append(cid)
        texts = [embed_text(meta, c) for c in chunks]
        hashes = [text_hash(t) for t in texts]
        keep_ids, new_idx = [], []
        for i, h in enumerate(hashes):
            if h not in redo and old.get(h):
                keep_ids.append((i, old[h].pop()))
            else:
                new_idx.append(i)
        # vectors for text already embedded elsewhere (another path with the same text)
        reuse = {}
        for i in new_idx:
            v = None if hashes[i] in redo else _f32_of_hash(con, hashes[i], f32, vq)
            if v is not None:
                reuse[i] = v
        todo = [i for i in new_idx if i not in reuse]
        # P5.8: vectors embedded on a remote GPU (vec-cache.sqlite) for the same text and model
        ask = [i for i in todo if hashes[i] not in redo]
        got = cached_vectors([texts[i] for i in ask], emb.tag)
        cached = {ask[k]: v for k, v in got.items()}
        reuse |= cached
        todo = [i for i in todo if i not in cached]
        st["cached"] = st.get("cached", 0) + len(cached)
        t1 = time.perf_counter()
        vecs = emb.encode([texts[i] for i in todo], batch=batch) if todo else np.zeros((0, DIM))
        st["embed_s"] += time.perf_counter() - t1
        gone = [cid for ids in old.values() for cid in ids]
        fresh = vq and _vq_fresh(con)
        fm = {k: meta.get(k) for k in ("gospel", "lang", "author", "year", "book_id", "pipeline")}

        def row(i):
            c = chunks[i]
            pdfs = [p for p, _ in c.pages]
            prs = [x for _, x in c.pages if x]
            return (r, c.line_start, c.line_end, min(pdfs) if pdfs else None,
                    max(pdfs) if pdfs else None, prs[0] if prs else None,
                    prs[-1] if prs else None, json.dumps(c.pages, ensure_ascii=False), c.tokens,
                    hashes[i], fm["book_id"], json.dumps(fm["gospel"] or []), fm["lang"],
                    json.dumps(fm["author"] or [], ensure_ascii=False), str(fm["year"] or ""),
                    fm["pipeline"], c.text)

        cols = ("path, line_start, line_end, pdf_start, pdf_end, printed_start, printed_end, "
                "pages, tokens, hash, book_id, gospel, lang, author, year, pipeline, text")
        for i, cid in keep_ids:
            con.execute(f"update chunks set ({cols}) = ({','.join('?' * 17)}) where id = ?",
                        row(i) + (cid,))
        vec_of = {i: vecs[k].astype(np.float32).tobytes() for k, i in enumerate(todo)} | reuse
        added = []
        for i in new_idx:
            cur = con.execute(f"insert into chunks ({cols}) values ({','.join('?' * 17)})", row(i))
            if f32:
                con.execute("insert into vec(rowid, embedding) values (?, ?)", (cur.lastrowid, vec_of[i]))
            added.append((cur.lastrowid, vec_of[i]))
        n_vq = _vq_put(con, added) if vq else 0
        # The old chunks go after the new ones came in: SQLite gives a freed largest id out again,
        # and a file re-chunked into as many chunks then kept the index's chunk count and largest
        # id, so side files holding the old text (FTS5, verse index) passed as fresh.
        con.executemany("delete from chunks where id = ?", [(c,) for c in gone])
        if f32:
            con.executemany("delete from vec where rowid = ?", [(c,) for c in gone])
        if vq:
            n_vq -= _vq_del(con, gone)
        n_db = con.execute("select count(*) from chunks where path = ?", (r,)).fetchone()[0]
        if n_db != len(chunks):
            con.rollback()
            raise LostText(f"{r}: {n_db} chunks in the index, the file has {len(chunks)}")
        con.execute("insert or replace into files values (?,?,?,?,?,?,?,?,?,?)",
                    (r, fm["book_id"], key, len(chunks), time.strftime("%Y-%m-%dT%H:%M:%S"),
                     json.dumps(fm["gospel"] or []), fm["lang"],
                     json.dumps(fm["author"] or [], ensure_ascii=False), str(fm["year"] or ""),
                     fm["pipeline"]))
        if fresh:
            _vq_restamp(con, n_vq)
        con.commit()                    # one transaction over the index and the attached .vecq
        st["files"] += 1
        st["chunks"] += len(chunks)
        st["embedded"] += len(todo)
        st["reused"] += len(keep_ids) + len(reuse)
        st["dropped"] += len(gone)
        rate = len(todo) / (time.perf_counter() - t1) if todo else 0
        log(f"{r}: {len(chunks)} chunks, {len(todo)} embedded ({rate:.1f}/s), "
            f"{len(keep_ids) + len(reuse)} reused, {len(gone)} dropped")
    vq_detach(con)
    return st


def drop_paths(con, paths) -> dict:
    """Delete these files' chunks, vectors and file rows (a book removed from the corpus)."""
    n, files, n_vq = 0, 0, 0
    vq = vq_attach(con)
    f32 = has_f32(con)
    fresh = vq and _vq_fresh(con)
    for p in paths:
        ids = [c for (c,) in con.execute("select id from chunks where path = ?", (p,))]
        if f32:
            con.executemany("delete from vec where rowid = ?", [(c,) for c in ids])
        if vq:
            n_vq -= _vq_del(con, ids)
        con.execute("delete from chunks where path = ?", (p,))
        files += con.execute("delete from files where path = ?", (p,)).rowcount
        n += len(ids)
    if fresh:
        _vq_restamp(con, n_vq)
    con.commit()
    vq_detach(con)
    return {"dropped_files": files, "dropped_chunks": n}


def prune(con, present: set[str]) -> int:
    gone = [p for (p,) in con.execute("select path from files") if p not in present]
    return drop_paths(con, gone)["dropped_chunks"]


# ---------------------------------------------------------------- search

@dataclass
class Filters:
    gospel: str | None = None
    lang: str | None = None
    author: str | None = None
    year: str | None = None
    genre: str | None = None        # P6.0e: read from each file's front matter (not in the index)
    lib_root: Path | None = None
    # P8.3q: leave out books by author family name or by book_id (lists, or comma-separated text)
    not_author: list[str] | str | None = None
    not_book: list[str] | str | None = None

    @staticmethod
    def _list(v) -> list[str]:
        if not v:
            return []
        if isinstance(v, str):
            v = re.split(r"[;,|]", v)
        return [x.strip() for x in v if x and x.strip()]

    def where(self) -> tuple[str, list]:
        """SQL condition on `chunks` (author and year matched in Python, see `paths`)."""
        cond, args = [], []
        if self.gospel:
            cond.append("lower(gospel) like ?")
            args.append(f"%{self.gospel.lower()}%")
        if self.lang:
            cond.append("lang = ?")
            args.append(self.lang)
        return (" and ".join(cond) or "1"), args

    def paths(self, con) -> list[str] | None:
        not_au = [LS.fold(a) for a in self._list(self.not_author)]
        not_bk = set(self._list(self.not_book))
        if not (self.gospel or self.lang or self.author or self.year or self.genre
                or not_au or not_bk):
            return None
        cond, args = self.where()
        out = []
        fam = LS.fold(self.author.split(",")[0].strip()) if self.author else ""
        for p, bid, au, yr in con.execute(f"select path, book_id, author, year from files where {cond}",
                                          args):
            if not_bk and (bid in not_bk or p in not_bk):
                continue
            aus = [LS.fold(a) for a in json.loads(au or "[]")]
            if self.author and not any(re.search(r"\b" + re.escape(fam), a) for a in aus):  # family name
                continue
            if not_au and any(re.search(r"\b" + re.escape(x), a) for x in not_au for a in aus):
                continue
            if not LS.year_ok(yr, self.year):
                continue
            if self.genre:
                f = LS.lib_path(self.lib_root or data_root(), p)
                if not f.exists() or not LS.genre_ok(LS.front(f), self.genre):
                    continue
            out.append(p)
        return out


# ---------------------------------------------------------------- fast KNN (P6.4c)
#
# `<index>.vecq.sqlite` (`semsearch.py vecq-index`, also run by `fts-index`) holds a 1-bit copy
# of every vector (sign of each dimension, 128 bytes) and an fp16 copy (2 KB). A query takes the
# KNN_CAND chunks nearest by Hamming distance over the bits (numpy popcount over a 46 MB array
# kept in memory), then ranks them by the fp16 dot product (cosine: the vectors are unit
# length). A filtered search over at most KNN_CAND chunks rescores all of them, so it is exact.
# Measured on the 140 questions: overlap@10 with the exact KNN 0.997, overlap@100 0.992,
# 20 ms against 0.54 s (P6.4c, decision 0066). Missing or stale file: the exact vec0 KNN, one
# stderr line per process. KNN_DEFAULT = "exact" (or BIBLICA_KNN=exact) turns it off.

KNN_DEFAULT = os.environ.get("BIBLICA_KNN", "bin")
KNN_CAND = 4000
KNN_READERS = 8                    # threads reading the candidates' vectors
VECQ_VERSION = "vecq-1"
_VECQ: dict[str, tuple] = {}
_VECQ_WARNED: set[str] = set()


def vecq_path(db: Path | str) -> Path:
    db = Path(db)
    return db.with_name(db.stem + ".vecq.sqlite")


# P8.31 (decision 0144): the fp16 copy is the vectors' source of truth. A writer (`index_files`,
# `drop_paths`) attaches the `.vecq` file to its connection as schema `vq` and writes the bit
# and fp16 rows of new chunks in the same transaction as the chunk rows (SQLite commits the
# two files atomically), then restamps the file when it was current before. An index that still
# has the float32 `vec` table keeps writing it as well; `strip-vec` drops it from a copy.

VQ_SCHEMA = """
create table if not exists vq.bits(id integer primary key, b blob not null);
create table if not exists vq.f16(id integer primary key, v blob not null);
create table if not exists vq.meta(k text primary key, v text);
"""


def _attached(con, name: str = "vq") -> bool:
    return any(r[1] == name for r in con.execute("pragma database_list"))


def vq_attach(con) -> bool:
    """Attach the index's `.vecq` file as schema `vq` for writing; a new, empty index gets a new
    file. False when the float32 `vec` table is the only store (an index from before P8.31
    whose `.vecq` is not built: `build_vecq` makes it from `vec` later). Raises NoVectors for
    an index with chunks and neither store."""
    if _attached(con):
        return True
    db = _db_file(con)
    if not db:
        return False
    f = vecq_path(db)
    new = not f.exists()
    if new:
        n = con.execute("select count(*) from chunks").fetchone()[0]
        if n and has_f32(con):
            return False
        if n:
            raise NoVectors(f"{db} has {n} chunks but no float32 `vec` table and no {f.name}")
    if con.in_transaction:
        con.commit()
    con.execute("attach database ? as vq", (str(f),))
    if new:
        con.execute("pragma vq.page_size=16384")
        con.executescript(VQ_SCHEMA)
        meta = _index_stamp(con) | {"version": VECQ_VERSION, "vectors": 0, "src": str(db),
                                    "built_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        con.executemany("insert or replace into vq.meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
    return True


def vq_detach(con) -> None:
    """Detach `vq` after a write, so the caller's connection does not hold the `.vecq` file
    open: on Windows a held file cannot be replaced (`build_vecq`'s os.replace, WinError 5)."""
    if _attached(con):
        if con.in_transaction:
            con.commit()
        con.execute("detach database vq")


def _vq_meta(con) -> dict:
    return {k: json.loads(v) for k, v in con.execute("select k, v from vq.meta")}


def _vq_fresh(con) -> bool:
    """The attached `.vecq` matches the index's chunks (stamp and version)."""
    m = _vq_meta(con)
    return m.get("version") == VECQ_VERSION and all(m.get(k) == v for k, v in _index_stamp(con).items())


def _vq_put(con, rows: list[tuple[int, bytes]]) -> int:
    """Bit and fp16 rows for (chunk id, float32 vector bytes); returns the rows added."""
    import numpy as np
    if not rows:
        return 0
    ids = [i for i, _ in rows]
    m = np.frombuffer(b"".join(v for _, v in rows), dtype=np.float32).reshape(len(rows), DIM)
    bits = np.packbits(m > 0, axis=1, bitorder="little")
    f16 = m.astype(np.float16)
    had = 0
    for k in range(0, len(ids), 900):
        part = ids[k:k + 900]
        had += con.execute(f"select count(*) from vq.f16 where id in ({','.join('?' * len(part))})",
                           part).fetchone()[0]
    con.executemany("insert or replace into vq.bits values (?, ?)", [(i, bits[j].tobytes()) for j, i in enumerate(ids)])
    con.executemany("insert or replace into vq.f16 values (?, ?)", [(i, f16[j].tobytes()) for j, i in enumerate(ids)])
    return len(ids) - had


def _vq_del(con, ids: list[int]) -> int:
    n = 0
    for k in range(0, len(ids), 900):
        part = ids[k:k + 900]
        ph = ",".join("?" * len(part))
        con.execute(f"delete from vq.bits where id in ({ph})", part)
        n += con.execute(f"delete from vq.f16 where id in ({ph})", part).rowcount
    return n


def _vq_restamp(con, delta: int) -> None:
    m = _vq_meta(con)
    meta = _index_stamp(con) | {"vectors": int(m.get("vectors") or 0) + delta,
                                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    con.executemany("insert or replace into vq.meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])


def _f32_of_hash(con, h: str, f32: bool, vq: bool) -> bytes | None:
    """float32 bytes of a vector the index already holds for this text hash (the fp16 copy
    widened when there is no float32 table)."""
    if f32:
        row = con.execute("select v.embedding from chunks c join vec v on v.rowid = c.id "
                          "where c.hash = ? limit 1", (h,)).fetchone()
        if row:
            return row[0]
    if vq:
        row = con.execute("select f.v from chunks c join vq.f16 f on f.id = c.id where c.hash = ? limit 1",
                          (h,)).fetchone()
        if row:
            import numpy as np
            return np.frombuffer(row[0], dtype=np.float16).astype(np.float32).tobytes()
    return None


def vectors_by_hash(db: Path | str, hashes: list[str]) -> dict[int, bytes]:
    """{position in `hashes`: float32 vector bytes} for the texts index `db` already holds
    (read-only): the float32 table when there is one, else the `.vecq` fp16 copy."""
    import numpy as np
    out: dict[int, bytes] = {}
    c = sqlite3.connect(ro_uri(db), uri=True)
    q = None
    try:
        f32 = False
        try:
            import sqlite_vec
            c.enable_load_extension(True)
            sqlite_vec.load(c)
            c.enable_load_extension(False)
            f32 = has_f32(c)
        except (ImportError, AttributeError, sqlite3.Error):
            pass
        f = vecq_path(db)
        if not f32 and f.exists():
            q = sqlite3.connect(ro_uri(f), uri=True)
        for i, h in enumerate(hashes):
            if f32:
                r = c.execute("select v.embedding from chunks c join vec v on v.rowid = c.id where c.hash = ? limit 1",
                              (h,)).fetchone()
                if r:
                    out[i] = r[0]
                continue
            if q is None:
                continue
            for (cid,) in c.execute("select id from chunks where hash = ?", (h,)):
                r = q.execute("select v from f16 where id = ?", (cid,)).fetchone()
                if r:
                    out[i] = np.frombuffer(r[0], dtype=np.float16).astype(np.float32).tobytes()
                    break
    finally:
        c.close()
        if q is not None:
            q.close()
    return out


def build_vecq(src: Path | str, out: Path | None = None, log=_log) -> dict:
    """The bit and fp16 copies of the vectors of index `src` (read-only), written to a
    temporary file and renamed over `out` (default `<index>.vecq.sqlite`). Read from the
    float32 `vec` table when the index has one; else (P8.31) from the index's own `.vecq` file,
    keeping only the rows of chunks the index holds (raises NoVectors when a chunk has none)."""
    import numpy as np
    out = vecq_path(src) if out is None else Path(out)
    if out.resolve() == Path(src).resolve():
        raise SystemExit("refusing to write the vector copies into the semantic index")
    s = sqlite3.connect(ro_uri(src), uri=True)
    try:
        import sqlite_vec
        s.enable_load_extension(True)
        sqlite_vec.load(s)
        s.enable_load_extension(False)
    except (ImportError, AttributeError, sqlite3.Error):
        pass
    f32 = has_f32(s)
    if not f32:
        old = vecq_path(src)
        if not old.exists():
            s.close()
            raise NoVectors(f"{src} has no float32 `vec` table and no {old.name}: nothing to build from")
        s.execute("attach database ? as old", (ro_uri(old),))
        miss = s.execute("select count(*), min(c.path) from chunks c where not exists "
                         "(select 1 from old.f16 f where f.id = c.id)").fetchone()
        if miss[0]:
            s.close()
            raise NoVectors(f"{miss[0]} chunks of {src} have no vector in {old.name} (first: {miss[1]}); "
                            f"re-index their files")
    stamp = _index_stamp(s)
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    d = sqlite3.connect(tmp)
    d.execute("pragma page_size=16384")                  # 2 KB rows: 4 KB pages waste half
    d.execute("pragma journal_mode=off")
    d.execute("pragma synchronous=off")
    d.execute("create table bits(id integer primary key, b blob not null)")
    d.execute("create table f16(id integer primary key, v blob not null)")
    d.execute("create table meta(k text primary key, v text)")
    t0, last, n = time.perf_counter(), -1, 0
    while True:
        if f32:
            rows = s.execute("select rowid, embedding from vec where rowid > ? order by rowid limit 5000",
                             (last,)).fetchall()
        else:                       # P8.31: the copy of the current fp16 rows (bits kept as built)
            rows = s.execute("select c.id, f.v, b.b from chunks c join old.f16 f on f.id = c.id "
                             "left join old.bits b on b.id = c.id where c.id > ? order by c.id limit 5000",
                             (last,)).fetchall()
        if not rows:
            break
        ids = [r[0] for r in rows]
        if f32:
            m = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), DIM)
            bits = [b.tobytes() for b in np.packbits(m > 0, axis=1, bitorder="little")]
            f16 = [v.tobytes() for v in m.astype(np.float16)]
        else:
            f16 = [r[1] for r in rows]
            bits = [r[2] if r[2] is not None else
                    np.packbits(np.frombuffer(r[1], dtype=np.float16) > 0, bitorder="little").tobytes()
                    for r in rows]
        d.executemany("insert into bits values (?, ?)", list(zip(ids, bits)))
        d.executemany("insert into f16 values (?, ?)", list(zip(ids, f16)))
        last, n = ids[-1], n + len(rows)
        if n % 100000 < 5000:
            log(f"vecq: {n} vectors, {time.perf_counter() - t0:.0f} s")
    meta = stamp | {"version": VECQ_VERSION, "vectors": n, "src": str(src),
                    "built_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    d.executemany("insert into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
    d.commit()
    d.close()
    s.close()
    os.replace(tmp, out)
    return meta | {"out": str(out), "s": round(time.perf_counter() - t0, 1),
                   "mb": round(out.stat().st_size / 1e6, 1)}


def _vecq_warn(msg: str) -> None:
    if msg not in _VECQ_WARNED:
        _VECQ_WARNED.add(msg)
        print(f"semsearch: {msg}; exact KNN", file=sys.stderr, flush=True)


def vecq_open(con):
    """(ids sorted, bits matrix, fp16 file path) for the index of `con`, loaded once per file
    version; None (exact KNN) when off, in memory, missing, of another version or stale."""
    if KNN_DEFAULT != "bin":
        return None
    db = _db_file(con)
    if not db:
        return None
    f = vecq_path(db)
    try:
        st = f.stat()
    except OSError:
        _vecq_warn(f"no {f.name} (build it with `semsearch.py vecq-index`)")
        return None
    try:
        dst = Path(db).stat()
        key = (st.st_mtime_ns, st.st_size, dst.st_mtime_ns, dst.st_size)
    except OSError:
        return None
    got = _VECQ.get(db)
    if got and got[0] == key:                            # neither file changed: no recount
        return got[1]
    now = _index_stamp(con)
    import numpy as np
    c = sqlite3.connect(ro_uri(f), uri=True)
    try:
        meta = {k: json.loads(v) for k, v in c.execute("select k, v from meta")}
        if meta.get("version") != VECQ_VERSION or any(meta.get(x) != now[x] for x in now):
            _vecq_warn(f"{f.name} is stale ({meta.get('chunks')} chunks, index {now['chunks']})")
            _VECQ[db] = (key, None)
            return None
        rows = c.execute("select id, b from bits order by id").fetchall()
    finally:
        c.close()
    ids = np.array([r for r, _ in rows], dtype=np.int64)
    bits = np.frombuffer(b"".join(b for _, b in rows), dtype=np.uint8).reshape(len(rows), DIM // 8)
    val = (ids, bits, str(f))
    _VECQ[db] = (key, val)
    return val


_POP = None


def _hamming(bits, qb):
    """Hamming distance of each row of `bits` to `qb` (numpy >= 2 popcount, else a table)."""
    import numpy as np
    x = np.bitwise_xor(bits, qb)
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x).sum(axis=1, dtype=np.int32)
    global _POP
    if _POP is None:
        _POP = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)
    return _POP[x].sum(axis=1, dtype=np.int32)


def close_side_files() -> None:
    """Close the cached verse-index connections and drop the fast-KNN cache (before a side
    file is replaced or deleted: Windows keeps open files locked, WinError 32)."""
    for db in list(_VERSE):
        _close_verse(db)
    _VECQ.clear()


def _close_verse(db: str) -> None:
    got = _VERSE.pop(db, None)
    if got and got[1] is not None:
        try:
            got[1].close()
        except sqlite3.Error:
            pass


def knn_bin(con, vq, qv, k: int, paths: list[str] | None) -> list[tuple[int, float]]:
    """Binary candidates, fp16 rescoring (see above)."""
    import numpy as np
    ids, bits, fpath = vq
    if paths is not None:
        ph = ",".join("?" * len(paths))
        allow = np.array(sorted(i for (i,) in con.execute(f"select id from chunks where path in ({ph})", paths)),
                         dtype=np.int64)
        pos = np.searchsorted(ids, allow)
        ok = (pos < len(ids)) & (ids[np.minimum(pos, len(ids) - 1)] == allow)
        pos = pos[ok]
        if len(pos) <= max(KNN_CAND, k):
            cand = ids[pos]
        else:
            qb = np.packbits(qv > 0, bitorder="little")
            dist = _hamming(bits[pos], qb)
            cand = ids[pos[np.argpartition(dist, KNN_CAND)[:KNN_CAND]]]
    else:
        qb = np.packbits(qv > 0, bitorder="little")
        dist = _hamming(bits, qb)
        c = min(max(KNN_CAND, k), len(ids))
        cand = ids[np.argpartition(dist, c - 1)[:c]] if c < len(ids) else ids
    if not len(cand):
        return []
    # Several readers: on a network disk each small read waits, so one reader is slow (P8.49).
    # A connection per part (under a ms), never cached: an open file stays locked on Windows.
    cl = sorted(int(x) for x in cand)
    size = min(900, max(1, -(-len(cl) // KNN_READERS)))     # 900: SQLite's variable limit

    def read(part: list[int]) -> list:
        fc = sqlite3.connect(ro_uri(fpath), uri=True)
        try:
            return fc.execute(f"select id, v from f16 where id in ({','.join('?' * len(part))})", part).fetchall()
        finally:
            fc.close()
    parts = [cl[i:i + size] for i in range(0, len(cl), size)]
    if len(parts) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(KNN_READERS) as ex:
            got = [r for rows in ex.map(read, parts) for r in rows]
    else:
        got = read(parts[0])
    rid = np.array([r for r, _ in got], dtype=np.int64)
    m = np.frombuffer(b"".join(v for _, v in got), dtype=np.float16).reshape(len(got), DIM)
    sc = m.astype(np.float32) @ np.asarray(qv, dtype=np.float32)
    order = np.lexsort((rid, -sc))[:k]
    return [(int(rid[j]), float(sc[j])) for j in order]


def knn_f16(con, qv, k: int, paths: list[str] | None) -> list[tuple[int, float]]:
    """P8.31 fallback for an index without the float32 table: exact cosine over every fp16 row
    of `<index>.vecq.sqlite` (streamed, 2 KB per chunk), keeping only ids the
    index holds (the file may be stale). Raises NoVectors when there is no such file."""
    import numpy as np
    db = _db_file(con)
    f = vecq_path(db) if db else None
    if f is None or not f.exists():
        raise NoVectors(f"index {db or '(in memory)'} has no float32 `vec` table and no "
                        f"{f.name if f else '.vecq.sqlite'}: run `semsearch.py vecq-index` or re-index")
    q = np.asarray(qv, dtype=np.float32)
    fc = sqlite3.connect(ro_uri(f), uri=True)
    rid_l, sc_l = [], []
    try:
        if paths is not None:
            ph = ",".join("?" * len(paths))
            cl = [i for (i,) in con.execute(f"select id from chunks where path in ({ph})", paths)]
            batches = (fc.execute(f"select id, v from f16 where id in ({','.join('?' * len(cl[i:i + 900]))})",
                                  cl[i:i + 900]).fetchall() for i in range(0, len(cl), 900))
        else:
            cur = fc.execute("select id, v from f16")
            batches = iter(lambda: cur.fetchmany(20000), [])
        keep = max(4 * k, k + 200)
        for got in batches:
            if not got:
                continue
            rid = np.array([r for r, _ in got], dtype=np.int64)
            m = np.frombuffer(b"".join(v for _, v in got), dtype=np.float16).reshape(len(got), DIM)
            sc = m.astype(np.float32) @ q
            if len(sc) > keep:
                top = np.argpartition(-sc, keep - 1)[:keep]
                rid, sc = rid[top], sc[top]
            rid_l.append(rid)
            sc_l.append(sc)
    finally:
        fc.close()
    if not rid_l:
        return []
    rid, sc = np.concatenate(rid_l), np.concatenate(sc_l)
    order = np.lexsort((rid, -sc))
    cand = [int(rid[j]) for j in order]
    have = set()
    for i in range(0, len(cand), 900):
        part = cand[i:i + 900]
        have |= {x for (x,) in con.execute(f"select id from chunks where id in ({','.join('?' * len(part))})", part)}
    return [(int(rid[j]), float(sc[j])) for j in order if int(rid[j]) in have][:k]


def semantic(con, emb: "Embedder", query: str, k: int, flt: Filters, qv=None,
             paths: list[str] | None = None) -> list[tuple[int, float]]:
    """k nearest chunks; `qv` reuses a query vector, `paths` narrows the filter's files.
    Binary candidates with fp16 rescoring when `<index>.vecq.sqlite` is fresh (P6.4c); else the
    exact vec0 KNN when the index still has its float32 table, else (P8.31) the exact fp16 KNN
    over the `.vecq` file (`knn_f16`)."""
    qv = emb.encode([query])[0] if qv is None else qv
    q = qv.tobytes()
    if paths is None:
        paths = flt.paths(con)
    if paths is not None and not paths:
        return []
    vq = vecq_open(con)
    if vq is not None:
        return knn_bin(con, vq, qv, k, paths)
    if not has_f32(con):
        return knn_f16(con, qv, k, paths)
    if paths is None:
        rows = con.execute("select rowid, distance from vec where embedding match ? and k = ? "
                           "order by distance", (q, k)).fetchall()
    elif not paths:
        return []
    else:
        ph = ",".join("?" * len(paths))
        rows = con.execute(f"select rowid, distance from vec where embedding match ? and k = ? and "
                           f"rowid in (select id from chunks where path in ({ph})) order by distance",
                           (q, k, *paths)).fetchall()
    return [(cid, 1.0 - d) for cid, d in rows]


STOP = set("""a an the and or of in on at to for from by with without about into over under
is are was were be been being do does did has have had not no but if then than that this these
those what which who whom whose why how where when does says say according view views role
il lo la i gli le un una uno di da del della dei delle degli al alla nel nella che e o per con
su tra fra come cosa quale quali perché dove quando secondo nel sul sulla non si è sono
le la les un une des du de et ou dans sur pour par avec que qui quoi comment pourquoi selon est
el los las unos unas y en por para con que como qué cuál según es son
der die das ein eine und oder in auf mit für von zu wie was warum nach ist sind
và của là những các một có không trong cho với theo như thế nào gì tại sao về được này đó
mark marco marc marcos markus matthew matteo matthieu mateo matthäus gospel vangelo évangile
evangelio evangelium commentators commentator commentary commentari scholars explain explains
interpret interprets interpretation mean meaning passage text verse
interpretations commentaries argue argues argued argument suggest suggests suggested propose proposes
proposed prefer prefers preferred discuss discusses discussed assess assesses judge judges defend
defends deny denies claim claims hold holds read reads reading readings published publish book
books page pages open find quote quotes cite cites cited expressed handle handles there their they
them commentatori commento commenti sostengono propongono pagina libro commentaire commentaires""".split())
# The last lines are question wording (P6.0f): words that ask about the literature, not about the text.
WORD = re.compile(r"[^\W\d_][^\W\d_'’-]{3,}", re.U)
GREEK_CH = re.compile(r"[Ͱ-Ͽἀ-῿]")
GREEK_WORD = re.compile(r"[Ͱ-Ͽἀ-῿][Ͱ-Ͽἀ-῿\u0300-\u036f]{2,}")
HEBREW_WORD = re.compile(r"[\u05d0-\u05ea][\u0591-\u05c7\u05d0-\u05ea]{1,}")   # P7.3
VI_CH = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯẠ-ỹ]")      # letters only Vietnamese uses
LANG_STOP = {
    "en": set("the and of is are was what which who how why does do in to with that this".split()),
    "it": set("il lo gli della delle degli che è sono perché come quale quali nel nella del per".split()),
    "fr": set("le les des du est sont que qui dans pour avec comment pourquoi selon une".split()),
    "es": set("el los las del es son que qué cómo por para según una con".split()),
    "de": set("der die das und ist sind wie was warum nach mit für von zu den dem".split()),
}

# P6.0f defaults (decision 0031): a plain word found in more than DF_MAX of the chunks (and in
# more than DF_MIN chunks, so small test indexes keep every word) is dropped from the rg side;
# at most MAX_WORDS words are searched, the rarest; the dropped words only re-rank the best
# RESCORE chunks. rg stops after RG_MAX_COUNT lines per file and term.
DF_SAMPLE = 4000
DF_MAX = 0.02
DF_MIN = 200
MAX_WORDS = 8
RG_MAX_COUNT = 300
RESCORE = 1000                     # chunks re-ranked with the common words
RG_PAR, RG_THREADS = 4, 2          # rg processes at once x threads each: 8 CPU workers at most


# Quoted phrases: "…", “…”, «…», and '…' only when the quote marks stand at word edges (so the
# possessive in "Marcus's … 'x'" does not open a phrase).
QUOTED = re.compile(r"[\"“«]([^\"“”«»]{4,80})[\"”»]|(?<![\w’'])'([^']{4,80})'(?![\w’])")


@dataclass
class Term:
    label: str
    rx: str                 # rg pattern
    kind: str               # ref | phrase | greek | name | word
    span: tuple | None = None   # ref: (first, last) verse key, from the parsed reference (P8.5x)


def query_lang(query: str) -> str | None:
    """'vi' when two or more Vietnamese-only letters, else a stopword vote (None if no vote)."""
    if len(VI_CH.findall(query)) >= 2:
        return "vi"
    words = [w.lower() for w in re.findall(r"[^\W\d_]+", query)]
    votes = {lang: sum(w in s for w in words) for lang, s in LANG_STOP.items()}
    best = max(votes, key=votes.get)
    return best if votes[best] else None


def query_terms(query: str) -> list[Term]:
    """Lexical terms of a query: Bible references, quoted phrases, Greek words, then other
    words of 4+ letters that are not stopwords (capitalised after the first word = `name`)."""
    from bibleref import find_refs
    out: list[Term] = []
    used = query
    for r in find_refs(query):
        if r.book and r.chapter:
            try:
                import verse_index as VI
                out.append(Term(r.text, LS.ref_regex(r.book, r.chapter, r.verse), "ref", VI.ref_span(r)))
                used = used.replace(r.text, " ")
            except Exception:
                pass
    for ph in (a or b for a, b in QUOTED.findall(used)):
        ph = ph.strip(" ,.;:?!()")
        if len(ph.split()) >= 2:
            out.append(Term(ph, r"(?i)" + r"\s+".join(re.escape(w) for w in ph.split()), "phrase"))
    seen = set()
    for g in GREEK_WORD.findall(used):               # Greek from 3 letters (ἵνα, ὅτι), always kept
        if g.lower() not in seen:
            seen.add(g.lower())
            out.append(Term(g, LS.greek_regex(g), "greek"))
    for h in HEBREW_WORD.findall(used):              # P7.3: pointed Hebrew is one term
        f = LS.fold(h)
        if len(f) >= 2 and f not in seen:
            seen.add(f)
            out.append(Term(h, r"\p{M}*".join(re.escape(c) for c in f) + r"\p{M}*", "greek"))
    first = True
    for m in WORD.finditer(used):
        w = m.group()
        lw = w.lower()
        is_first, first = first, False
        if lw in STOP or lw in seen or (HEBREW_WORD.match(w) and LS.fold(w) in seen):
            continue
        seen.add(lw)
        if GREEK_CH.search(w):
            out.append(Term(w, LS.greek_regex(w), "greek"))
        else:
            kind = "name" if w[0].isupper() and not is_first else "word"
            out.append(Term(w, r"(?i)\b" + re.escape(w), kind))
    return out


def query_patterns(query: str) -> list[tuple[str, str]]:
    """(label, rg pattern) for every term of a query (all of them; used for highlighting)."""
    return [(t.label, t.rx) for t in query_terms(query)]


def py_pattern(p: str) -> re.Pattern:
    return re.compile(p.replace(r"\p{M}*", "[̀-ͯ]*"))


_SAMPLES: dict[tuple, dict] = {}
_SPANS: dict[tuple, tuple] = {}      # (index key, path) -> (line starts, (line end, chunk id))


def hash_cut(n: int, want: int | None = None) -> str:
    """Hex prefix below which about `want` (DF_SAMPLE) of `n` uniformly spread text hashes
    fall; hashes are lowercase hex, so a string compare is a numeric one."""
    want = DF_SAMPLE if want is None else want
    if n <= want:
        return "g"                                   # above every hex digit: all chunks
    return format(int(16 ** 8 * want / n), "08x")


def chunk_sample(con) -> dict:
    """{"n": chunk count, "texts": a sample of about DF_SAMPLE chunk texts, "low": the same
    texts lowercased and joined by NUL, "joined": not lowercased, "ends": end offset of each text in "low", "df": cache},
    cached per index.

    P6.1b: the sample is the chunks whose text hash falls below a threshold (hash order), so it
    depends only on the chunk texts, not on row ids: an incremental reindex that appends new
    ids no longer swaps the sample (P6.0i, case df-sample-tied-to-chunk-ids). A chunk whose
    text did not change stays in or out of the sample."""
    n, mx = chunk_counts(con)
    db = next((r[2] for r in con.execute("pragma database_list") if r[1] == "main"), "")
    key = (db or id(con), n, mx)
    if key not in _SAMPLES:
        texts = [t for (t,) in con.execute(
            "select text from chunks where hash < ? order by hash, id", (hash_cut(n),))]
        ends, pos = [], 0
        for t in texts:
            pos += len(t) + 1
            ends.append(pos)
        _SAMPLES[key] = {"key": key, "n": n, "texts": texts, "low": "\0".join(t.lower() for t in texts),
                         "joined": "\0".join(texts),
                         "ends": ends, "df": {}}
    return _SAMPLES[key]


def forget_index(db: str, keep: tuple | None = None) -> None:
    """Drop the cached samples, spans and book names of index file `db` (after a reload), except
    the ones of its current content `keep` = (chunks, largest id)."""
    def gone(k) -> bool:
        return k[0] == db and (keep is None or tuple(k[1:3]) != tuple(keep))
    for k in [k for k in _SAMPLES if gone(k)]:
        _SAMPLES.pop(k, None)
    for k in [k for k in _SPANS if gone(k[0])]:
        _SPANS.pop(k, None)
    for k in [k for k in _NAMES if gone(k)]:
        _NAMES.pop(k, None)
    for k in [k for k in _INDEX_PATH if gone(k[0])]:
        _INDEX_PATH.pop(k, None)
    if keep is None:                     # P6.3b/P6.4c: the router's verse connection, the KNN bits
        _close_verse(db)
        _VECQ.pop(db, None)


def est_df(con, t: "Term | str", sample: dict | None = None) -> float:
    """Estimated number of chunks holding a term (from the sample). Plain words are matched
    on the lowercased sample (fast); other patterns text by text. `sample`: chunk_sample(con),
    when the caller has it (each chunk_sample call counts the chunks, about 4 ms)."""
    import bisect
    s = sample or chunk_sample(con)
    rx = t if isinstance(t, str) else t.rx
    if rx not in s["df"]:
        ends, hit, pos = s["ends"], 0, 0
        if not isinstance(t, str) and t.kind in ("word", "name"):
            w, low = t.label.lower(), s["low"]          # str.find: about 20 times faster than re
            while (i := low.find(w, pos)) >= 0:
                if i and (low[i - 1].isalnum() or low[i - 1] == "_"):
                    pos = i + 1                         # not at a word start: keep looking
                    continue
                d = bisect.bisect_right(ends, i)        # count each text once, then skip it
                hit += 1
                if d >= len(ends):
                    break
                pos = ends[d]
        else:
            c, text = py_pattern(rx), s["joined"]
            while (m := c.search(text, pos)):
                d = bisect.bisect_right(ends, m.start())
                hit += 1
                if d >= len(ends):
                    break
                pos = ends[d]
        s["df"][rx] = hit * s["n"] / max(1, len(s["texts"]))
    return s["df"][rx]


# P6.14: Vietnamese function words and common book words, without tone marks. A question typed
# without marks is Vietnamese when it holds several of them.
VI_PLAIN = frozenset("cua khong nguoi trong duoc nhung the nao sao chua duc giesu kito thanh tin mung "
                     "voi cac mot gi nhu khi theo ve cho la va co den tu vi thay ba".split())
# Words that carry no subject, left out of the word search.
VI_STOP = frozenset("la va cua cac co cho trong the nao gi vi sao ra khi voi mot nhung duoc hay "
                    "o do den tu ve thi ma nhu nay ay de bi boi len xuong lai rat da se dang "
                    "phai nen theo dieu nguoi ta khong chang cung con".split())
VI_SYLLABLE = re.compile(r"(ngh|ng|nh|ch|th|tr|ph|gi|kh|gh|qu|[bcdghklmnpqrstvx])?[aeiouy]{1,3}(ch|nh|ng|[cmnpt])?")
# English glue words (several are Vietnamese syllables once the marks are gone: "the", "to", "be")
EN_GLUE = frozenset("the in to a of and is be or on me he it at".split())
VI_VARIANTS = ("syllables", "pairs", "both")
VI_WEIGHT = 2.0         # the word list against the meaning order, among Vietnamese passages


def _vi_plain_words(s: str) -> list[str]:
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return re.findall(r"[a-z]+", "".join(c for c in s if not unicodedata.combining(c)))


def _english(words: list[str]) -> bool:
    return sum(w in EN_GLUE for w in words) >= 0.4 * len(words)


def vietnamese(query: str) -> bool:
    """The question is Vietnamese, with tone marks or without."""
    if query_lang(query) == "vi":
        return True
    words = _vi_plain_words(query)
    if len(words) < 3 or _english(words):
        return False
    # nearly every word shaped like a Vietnamese syllable, and at least two common ones
    return (len(VI_PLAIN.intersection(words)) >= 2          # distinct: English repeats "the"
            and sum(bool(VI_SYLLABLE.fullmatch(w)) for w in words) >= 0.75 * len(words))


def vi_words(con, query: str, flt: Filters, n: int, variant: str = "pairs") -> list[tuple[int, float]]:
    """Word search over the Vietnamese books only. Vietnamese writes one word as several
    syllables, so neighbouring pairs are searched as phrases; the text index folds tone marks."""
    if not vietnamese(query):
        return []
    words = _vi_plain_words(query)
    pairs = [f'"{a} {b}"' for a, b in zip(words, words[1:]) if not (a in VI_STOP and b in VI_STOP)]
    singles = [f'"{w}"' for w in words if w not in VI_STOP]
    terms = {"syllables": singles, "pairs": pairs, "both": pairs + singles}[variant]
    paths = [p for (p,) in con.execute("select path from files where lang = 'vi'")]
    allowed = flt.paths(con)
    if allowed is not None:
        allowed = set(allowed)
        paths = [p for p in paths if p in allowed]
    if not (terms and paths):
        return []
    try:
        fc = fts_connect(_db_file(con))
    except FtsMissing:
        return []
    try:
        return fts_rank(fc, " OR ".join(dict.fromkeys(terms)), paths, n)
    finally:
        fc.close()


VI_SMOOTH = 0.9         # weight of the pair count against the single syllable count in restore_marks
VI_PAIR_MIN = 3         # a syllable pair this often in the books counts as Vietnamese
VI_PAIR_SHARE = 0.75    # share of such pairs that makes a short query Vietnamese
VI_CHOICES = 8          # marked forms tried for one plain syllable
VI_RARE = 0.01          # least share of the usual form's count for another form to be tried
_vi_counts: dict = {}
_vi_lock = threading.Lock()       # the web server's request threads share the counts


def _vi_model(con) -> tuple[dict, collections.Counter, collections.Counter, collections.Counter]:
    """Syllable and syllable-pair counts of the Vietnamese books in this index: the dictionary
    restore_marks reads. Built on first use (about 3,000 passages), kept per index."""
    db = _db_file(con)
    key = (db, Path(db).stat().st_mtime_ns if db else id(con))
    with _vi_lock:
        if key not in _vi_counts:
            built = _vi_build(con)
            _vi_counts.clear()
            _vi_counts[key] = built
        return _vi_counts[key]


def _vi_build(con) -> tuple[dict, collections.Counter, collections.Counter, collections.Counter]:
    one, two = collections.Counter(), collections.Counter()
    for (text,) in con.execute("select c.text from chunks c join files f on f.path = c.path where f.lang = 'vi'"):
        for part in re.split(r"[^\w\s]+", unicodedata.normalize("NFC", text).lower()):
            w = part.split()
            one.update(w)
            two.update(zip(w, w[1:]))
    forms: dict = {}
    for w, c in one.most_common():
        plain = _vi_plain_words(w)
        if len(plain) == 1 and len(plain[0]) == len(w):
            lst = forms.setdefault(plain[0], [])
            # a form far rarer than the usual one is mostly an OCR slip ("ngón" for "ngôn")
            if len(lst) < VI_CHOICES and (not lst or c >= VI_RARE * one[lst[0]]):
                lst.append(w)
    plain_pairs: collections.Counter = collections.Counter()
    bare = {w: "".join(_vi_plain_words(w)) for w in one}
    for (a, b), c in two.items():
        plain_pairs[(bare[a], bare[b])] += c
    return forms, one, two, plain_pairs


def _reads_as_vi(con, query: str) -> bool:
    """A short topic without function words ("Cay nho va canh nho"): every word shaped like a
    Vietnamese syllable, and most neighbouring pairs written by the Vietnamese books."""
    words = _vi_plain_words(query)
    if (len(words) < 3 or _english(words)
            or sum(bool(VI_SYLLABLE.fullmatch(w)) for w in words) < 0.75 * len(words)):
        return False
    pairs = _vi_model(con)[3]
    return sum(pairs[p] >= VI_PAIR_MIN for p in zip(words, words[1:])) >= VI_PAIR_SHARE * (len(words) - 1)


def restore_marks(con, query: str) -> str:
    """P6.14: a Vietnamese question typed without tone marks, with the marks put back from how
    the Vietnamese books write those syllables (most likely sequence by pair counts). Any other
    question, and a word the books never write, is left as it is."""
    if VI_CH.search(query) or not (vietnamese(query) or _reads_as_vi(con, query)):
        return query
    words = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[^\W\d_]+", query)]
    if not words:
        return query
    forms, one, two, _ = _vi_model(con)
    total = sum(one.values()) or 1
    best: dict = {"": (0.0, [])}              # last form -> (log score, forms so far)
    for _, _, w in words:
        step = {}
        for f in forms.get(w.lower()) or [w.lower()]:
            single = (one[f] + 0.5) / total
            step[f] = max((score + math.log(VI_SMOOTH * (two[(prev, f)] / one[prev] if one[prev] else 0.0)
                                            + (1 - VI_SMOOTH) * single), path + [f])
                          for prev, (score, path) in best.items())
        best = step
    out, end = [], 0
    for (a, b, w), f in zip(words, max(best.values())[1]):
        if f != w.lower():
            w = f.upper() if w.isupper() and len(w) > 1 else f[:1].upper() + f[1:] if w[:1].isupper() else f
        out += [query[end:a], w]
        end = b
    return "".join(out) + query[end:]


def vi_order(con, query: str, flt: Filters, ranked: list[tuple[int, float]], k: int) -> list[tuple[int, float]]:
    """P6.14 (decision 0179): for a Vietnamese question, reorder the places Vietnamese books
    already hold among the first `k`, by words and meaning together. Every other book keeps
    its place, so what a foreign-language book answers is not changed."""
    top = ranked[:k]
    ids = [c for c, _ in ranked]
    ph = ",".join("?" * len(ids))
    vi = {c for (c,) in con.execute(
        f"select c.id from chunks c join files f on f.path = c.path where f.lang = 'vi' and c.id in ({ph})", ids)}
    if not any(c in vi for c, _ in top):
        return top
    words = vi_words(con, query, flt, 100)
    if not words:
        return top
    mine = [(c, 0.0) for c in ids if c in vi]
    order = iter(c for c, _ in rrf([mine, words], len(mine) + len(words), weights=[1.0, VI_WEIGHT]))
    return [(next(order), s) if c in vi else (c, s) for c, s in top]


def foreign_query(query: str, flt: Filters) -> bool:
    """The question's own words will not be in the books: Vietnamese, or a language filter
    that differs from the question language."""
    ql = query_lang(query)
    return ql == "vi" or bool(flt.lang and ql and flt.lang != ql)


def lexical_plan(con, query: str, flt: Filters) -> list[Term]:
    """The terms rg searches: references, Greek and (unless the query is foreign) quoted
    phrases always; words only when rare enough, at most MAX_WORDS, rarest first. In a foreign
    query only names without Vietnamese letters stay (Wrede, Chrysostom, Lane)."""
    foreign = foreign_query(query, flt)
    keep, words = [], []
    for t in query_terms(query):
        if t.kind in ("ref", "greek"):
            keep.append(t)
        elif t.kind == "phrase":
            if not foreign:
                keep.append(t)
        elif foreign and (t.kind == "word" or VI_CH.search(t.label)):
            continue
        else:
            words.append(t)
    if words:
        n = chunk_sample(con)["n"]
        lim = max(DF_MIN, DF_MAX * n)
        rated = sorted(((est_df(con, t), i, t) for i, t in enumerate(words)), key=lambda x: x[:2])
        rare = [t for d, _, t in rated if d <= lim]
        keep += rare[:MAX_WORDS]
        for t in rare[MAX_WORDS:] + [t for d, _, t in rated if d > lim]:
            keep.append(Term(t.label, t.rx, "common"))   # not searched; only adds to the score
    return keep


def exact_plan(plan: list[Term]) -> list[Term]:
    """The plan of the rg-only mode ("Exact words"): when every word is frequent ("common", left
    to the semantic leg in hybrid), rg has nothing to search and the answer would be empty
    (`parable`, `regno di Dio`: 0 hits since P6.0). Then the frequent words are searched after
    all, rarest first, at most MAX_WORDS (P8.5a-fix)."""
    if any(t.kind != "common" for t in plan):
        return plan
    common = [t for t in plan if t.kind == "common"]
    return [Term(t.label, t.rx, "word") for t in common[:MAX_WORDS]] + common[MAX_WORDS:]


def lexical_strength(plan: list[Term]) -> str:
    """'strong' when rg has a reference, phrase or Greek term; 'weak' with words only; 'none'."""
    plan = [t for t in plan if t.kind != "common"]
    if any(t.kind in ("ref", "phrase", "greek") for t in plan):
        return "strong"
    return "weak" if plan else "none"


def lexical(con, query: str, k: int, flt: Filters, lib_root: Path | None = None,
            plan: list[Term] | None = None, timing: dict | None = None) -> list[tuple[int, float]]:
    plan = lexical_plan(con, query, flt) if plan is None else plan
    files = lexical_files(con, plan, flt, lib_root)
    if not files:
        return []
    t0 = time.perf_counter()
    found = lexical_grep(plan, files)
    t1 = time.perf_counter()
    out = lexical_score(con, plan, found, k)
    if timing is not None:
        timing["rg"] = timing.get("rg", 0.0) + t1 - t0
        timing["rg_score"] = timing.get("rg_score", 0.0) + time.perf_counter() - t1
    return out


def lexical_files(con, plan: list[Term], flt: Filters, lib_root: Path | None = None) -> list[Path]:
    """The library files rg reads for `plan` (none when the plan has no searched term)."""
    if not any(t.kind != "common" for t in plan):
        return []
    paths = flt.paths(con)
    if paths is None:
        paths = [p for (p,) in con.execute("select path from files")]
    root = lib_root or flt.lib_root or data_root()
    return [root / p for p in paths]


def lexical_grep(plan: list[Term], files: list[Path]) -> list[list]:
    """rg lines per searched term. Uses no SQLite connection, so it can run in a thread while
    the semantic side uses the connection (P6.0h)."""
    pats = [t for t in plan if t.kind != "common"]
    use_rg = bool(LS.rg_path())

    def grep_one(t: Term) -> list:
        rx = t.rx if use_rg else py_pattern(t.rx).pattern     # libsearch falls back to Python re
        return list(LS.grep(rx, files, max_count=RG_MAX_COUNT, threads=RG_THREADS,
                            multiline=t.kind == "phrase"))     # library lines are often hard-wrapped

    # One rg per term, a few at once: one ORed pattern with (?i) over every term was
    # 100-300 times slower than the terms one by one (P6.0f).
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(RG_PAR if use_rg else 1) as ex:
        return list(ex.map(grep_one, pats))


def lexical_score(con, plan: list[Term], found: list[list], k: int) -> list[tuple[int, float]]:
    """Chunks holding the rg lines, scored by the idf of their terms; common words re-rank."""
    import bisect
    pats = [t for t in plan if t.kind != "common"]
    common = [t for t in plan if t.kind == "common"]
    spans: dict[str, tuple[list[int], list[tuple[int, int]]] | None] = {}
    key = chunk_sample(con)["key"]
    hits: dict[int, set[int]] = {}                       # chunk id -> term indexes
    for j, lines in enumerate(found):
        for path, ln, _ in lines:
            r = index_path(con, path, key)
            if r not in spans:
                spans[r] = _SPANS.get((key, r))
            if spans[r] is None:
                rows = con.execute("select line_start, line_end, id from chunks where path = ? "
                                   "order by line_start", (r,)).fetchall()
                spans[r] = _SPANS[(key, r)] = ([a for a, _, _ in rows], [(b, c) for _, b, c in rows])
            starts, ends = spans[r]
            i = bisect.bisect_right(starts, ln) - 1
            if i >= 0 and ln <= ends[i][0]:
                hits.setdefault(ends[i][1], set()).add(j)
    if not hits:
        return []
    n = chunk_sample(con)["n"]
    idf = [math.log(1 + n / (est_df(con, t) + 0.5)) for t in pats]
    scored = [(cid, sum(idf[j] for j in s)) for cid, s in hits.items()]
    scored.sort(key=lambda x: (-x[1], x[0]))
    if common:                       # common words re-rank the best chunks found by the rare terms
        top = scored[:RESCORE]
        cidf = [math.log(1 + n / (est_df(con, t) + 0.5)) for t in common]
        crx = [py_pattern(t.rx) for t in common]
        ph = ",".join("?" * len(top))
        text = dict(con.execute(f"select id, text from chunks where id in ({ph})", [c for c, _ in top]))
        top = [(c, s + sum(w for w, rx in zip(cidf, crx) if rx.search(text.get(c, "")))) for c, s in top]
        scored = sorted(top, key=lambda x: (-x[1], x[0])) + scored[RESCORE:]
    return scored[:k]


_NAMES: dict[tuple, list] = {}
NAMED_MAX_TITLE_BOOKS = 3          # a title shared by more books is generic ("The Gospel of Mark")
# P6.13: biblical names and plain words that the library's author fields also hold ("Jesus",
# "Paul", "Bible"); a question that uses one does not name a book.
NOT_AUTHOR = frozenset("""jesus christ christian john peter paul mark luke matthew james david maria
    mary moses abraham jacob joseph isaiah timothy hillel egypt temple bible scripture revelation
    pentateuch genesis paolo pietro giovanni marco luca matteo giacomo giacobbe giuseppe pablo pedro
    juan jean pierre johannes petrus paulus""".split())


def book_names(con, lib_root: Path | None = None) -> list[tuple[str, set[str], str]]:
    """(path, author family names, folded short title) per indexed file, cached per index."""
    key = chunk_sample(con)["key"]
    if key not in _NAMES:
        out = []
        for p, au in con.execute("select path, author from files"):
            fams = set()
            for a in json.loads(au or "[]"):
                a = re.sub(r"\(.*?\)", "", a).strip()
                f = a.split(",")[0].strip() if "," in a else (a.split()[-1] if a.split() else "")
                if len(f) >= 4 and f.lower() not in STOP and f.lower() not in NOT_AUTHOR:
                    fams.add(f)
            f = LS.lib_path(lib_root or data_root(), p)
            title = LS.front(f).get("title") or "" if f.exists() else ""
            short = re.split(r"[.:(\[]", str(title))[0].strip()
            out.append((p, fams, LS.fold(short) if len(short) >= 12 else ""))
        _NAMES[key] = out
    return _NAMES[key]


def named_author(con, query: str, flt: Filters) -> bool:
    """The query holds an author's family name, not only words of a book's title."""
    return any(re.search(r"\b" + re.escape(f) + r"\b", query)
               for _, fams, _ in book_names(con, flt.lib_root) for f in fams)


def named_paths(con, query: str, flt: Filters) -> list[str]:
    """Files whose author's family name (as a capitalised word) or short title is in the
    query: "In Jacobsen's Mark …", "Nel commentario «Marco. Vangelo di una notte» …"."""
    fq = LS.fold(query)
    by_title = [p for p, _, t in book_names(con, flt.lib_root) if t and t in fq]
    if len(by_title) > NAMED_MAX_TITLE_BOOKS:
        by_title = []
    by_author = [p for p, fams, _ in book_names(con, flt.lib_root)
                 if any(re.search(r"\b" + re.escape(f) + r"\b", query) for f in fams)]
    out = sorted(set(by_title) | set(by_author))
    allowed = flt.paths(con)
    return [p for p in out if allowed is None or p in set(allowed)]


def rrf(lists: list[list[tuple[int, float]]], k: int, rrf_k: int = RRF_K,
        weights: list[float] | None = None) -> list[tuple[int, float]]:
    score: dict[int, float] = {}
    for n, lst in enumerate(lists):
        w = weights[n] if weights else 1.0
        for rank, (cid, _) in enumerate(lst, 1):
            score[cid] = score.get(cid, 0.0) + w / (rrf_k + rank)
    return sorted(score.items(), key=lambda x: (-x[1], x[0]))[:k]


# RRF weights against semantic 1.0, halved in P6.13 (decision 0168; before: lexical 1.0/0.5,
# named 1.0): on the 40 questions outside Mark and Matthew the two lists pulled results down.
LEX_WEIGHT = {"strong": 0.5, "weak": 0.25}    # the lexical list
NAMED_WEIGHT = 0.5                            # the named-books list (times the router's `named`)
AUTHOR_WEIGHT = 1.0                           # the same list when the query names an author (decision 0171)


def fuse(lex: list[tuple[int, float]], sem: list[tuple[int, float]], k: int, strength: str,
         foreign: bool = False, named: list[tuple[int, float]] | None = None,
         author: bool = False) -> list[tuple[int, float]]:
    """Hybrid ranking (P6.0f, decision 0031).

    - Foreign query (Vietnamese, or a language filter unlike the question) or no rg terms:
      the semantic list alone; rg had hit@10 0.00 on Vietnamese questions.
    - Otherwise weighted RRF (k = 60): lexical weight 0.5 when it has a reference, phrase or
      Greek term ('strong'), 0.25 with plain words only ('weak'); semantic 1.0 (LEX_WEIGHT).
    - Named books (an author or a title of the library in the query): a semantic search inside
      those books is fused (RRF, NAMED_WEIGHT) with the ranking above."""
    if foreign or strength == "none" or not lex:
        base = sem
    else:
        base = rrf([lex, sem], max(len(lex), len(sem), k) * 2, weights=[LEX_WEIGHT[strength], 1.0])
    if named:
        return rrf([base, named], k, weights=[1.0, AUTHOR_WEIGHT if author else NAMED_WEIGHT])
    return base[:k]


# ---------------------------------------------------------------- query router (P6.3b)
#
# The hybrid picks its fusion knobs from the query alone (no LLM, no labels), decision 0065:
#   foreign  Vietnamese, or a language filter unlike the question: semantic, plus the verse-index
#            list of its Bible references (weight 0.5); the words would not be in the books.
#   greek    a Greek or Hebrew term: today's fusion (decision 0031, P6.3c, P7.3).
#   ref      a Bible reference: today's fusion, plus the verse index's commented-passage list
#            (pericope headings, P6.5 `passage_lookup`, weight 0.25).
#   phrase   a quoted phrase: today's fusion.
#   words    plain words only: semantic alone (the words-only lexical list, RRF weight 0.5 then,
#            lost nDCG@10 on qrels.v4: 0.775 against 0.808 for semantic alone), and the
#            named-books list at half its weight.
# Named books (an author or title in the query) are fused in for every class, at NAMED_WEIGHT.
# Picked on the 140 eval questions by 5-fold cross-validation, 10 repeats (P6.3b, report.md);
# the lexical and named weights were halved on 180 questions (P6.13, decision 0168).

ROUTER_DEFAULT = True
ROUTER = {"foreign": {"verse": 0.5}, "ref": {"passage": 0.25}, "words": {"weak": 0.0, "named": 0.5}}


def route(plan: list[Term], foreign: bool) -> str:
    """Router class of a query: foreign | greek | ref | phrase | words | none."""
    if foreign:
        return "foreign"
    kinds = {t.kind for t in plan if t.kind != "common"}
    for c in ("greek", "ref", "phrase"):
        if c in kinds:
            return c
    return "words" if kinds else "none"


_VERSE: dict[str, tuple] = {}


def verse_con(db_file: str):
    """Read-only verse-index connection for index file `db_file` (cached; None when the
    `<index>.refs.sqlite` file is missing or stale: the router then skips its verse legs,
    with one stderr line per process)."""
    if not db_file:
        return None
    import verse_index as VI
    f = VI.refs_path(db_file)
    try:
        st = f.stat()
        stamp = (st.st_mtime_ns, st.st_size, Path(db_file).stat().st_mtime_ns)
    except OSError:
        stamp = None
    got = _VERSE.get(db_file)
    if got and got[0] == stamp:
        return got[1]
    if got:
        _close_verse(db_file)                            # the file changed: never leak the old one
    con = None
    if stamp is not None:
        try:
            con = VI.open_index(db_file)
        except (VI.StaleIndex, sqlite3.Error) as e:
            print(f"semsearch: router verse legs off ({e})", file=sys.stderr)
    elif not got:
        print(f"semsearch: router verse legs off (no {f.name})", file=sys.stderr)
    _VERSE[db_file] = (stamp, con)
    return con


def verse_legs(con, plan: list[Term], flt: Filters, n: int, want: dict) -> list[tuple[list, float]]:
    """(ranked list, weight) of the verse-index legs `want` asks for ("verse": chunks citing the
    plan's references, "passage": chunks whose commented passage holds them), filtered like
    the query, n deep."""
    refs = [t for t in plan if t.kind == "ref"]
    want = {k: w for k, w in want.items() if k in ("verse", "passage") and w}
    if not refs or not want:
        return []
    vc = verse_con(_db_file(con))
    if vc is None:
        return []
    import verse_index as VI
    spans = [sp for sp in (t.span or VI.query_span(t.label) for t in refs) if sp]
    if not spans:
        return []
    ok = flt.paths(con)
    ok = None if ok is None else set(ok)
    out = []
    for leg, w in want.items():
        fn = VI.lookup if leg == "verse" else VI.passage_lookup
        lists = [fn(vc, a, z, limit=n) for a, z in spans]
        lst = lists[0] if len(lists) == 1 else rrf(lists, n)
        if ok is not None and lst:
            ids = [c for c, _ in lst]
            path = dict(con.execute(f"select id, path from chunks where id in ({','.join('?' * len(ids))})", ids))
            lst = [(c, x) for c, x in lst if path.get(c) in ok]
        if lst:
            out.append((lst, w))
    return out


def fuse_routed(lex: list[tuple[int, float]], sem: list[tuple[int, float]], k: int, strength: str,
                foreign: bool, named: list[tuple[int, float]] | None, knobs: dict,
                extra: list[tuple[list, float]], author: bool = False) -> list[tuple[int, float]]:
    """`fuse` with the router's knobs: `weak` replaces the words-only lexical weight (0 drops
    the lexical list), `named` the named-books weight (default 1), then the verse-index legs
    are RRF-fused with the result (weight 1)."""
    if strength == "weak" and "weak" in knobs and not knobs["weak"]:
        lex = []
    w = dict(LEX_WEIGHT)
    if "weak" in knobs and knobs["weak"]:
        w["weak"] = knobs["weak"]
    if foreign or strength == "none" or not lex:
        base = sem
    else:
        base = rrf([lex, sem], max(len(lex), len(sem), k) * 2, weights=[w[strength], 1.0])
    if named and knobs.get("named", 1.0):
        base = rrf([base, named], max(k, 2 * len(named)), weights=[1.0, (AUTHOR_WEIGHT if author else NAMED_WEIGHT) * knobs.get("named", 1.0)])
    if extra:
        return rrf([base[:max(k, len(sem))]] + [l for l, _ in extra], k,
                   weights=[1.0] + [x for _, x in extra])
    return base[:k]


# ---------------------------------------------------------------- FTS5 BM25 lexical leg (P6.3)
#
# The default lexical side since P6.3c (decision 0038, accepting 0036); `--lex rg` keeps rg.
# The FTS table lives in its own file next to the index (`<index>.fts5.sqlite`), so building it
# never writes the semantic index. When that file is missing or stale the search warns once on
# stderr and runs rg instead (`fts_fallback`); it never fails for want of the table.

LEX_DEFAULT = "fts5"
LEX_CHOICES = ("rg", "fts5")
FTS_VERSION = "fts5-fold-1"
# P6.3d (agentic-retrieval F-444: a document's name in the sparse index and before the reranker):
# `fts-index --head` adds a second FTS column `head` per chunk (the book line "Author, Title
# (year)" and the last HEAD_LEVELS headings above the chunk) and a table `head(id, text)` the
# reranker can put before the chunk; bm25 weighs the head column HEAD_WEIGHT. On by default
# (decision 0079). The head before the reranked chunk (RERANK_HEAD) lost recall@10 -0.012 on
# qrels.v4 and stays off.
FTS_HEAD_VERSION = "fts5-fold-head-1"
FTS_VERSIONS = (FTS_VERSION, FTS_HEAD_VERSION)
FTS_HEAD_DEFAULT = True            # P6.3d, decision 0079: qrels.v4 nDCG@10 +0.003, author/title +0.02
HEAD_LEVELS = 2
HEAD_WEIGHT = 1.0
HEAD_MAX = 300                     # characters of the heading trail
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FTS_MAP = str.maketrans({"đ": "d", "Đ": "d", "ς": "σ", "ø": "o", "Ø": "o", "ł": "l", "Ł": "l",
                          "ß": "ss", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe"})
FTS_TOK = re.compile(r"\w+", re.U)


def fts_fold(s: str) -> str:
    """Accent and case fold for the FTS table and its queries: NFD, combining marks dropped
    (polytonic Greek breathings and accents, Hebrew points, Latin accents), lower case, final
    sigma to σ, đ to d. FTS5's own `remove_diacritics` leaves Greek, Hebrew and đ alone."""
    s = unicodedata.normalize("NFD", s.translate(_FTS_MAP))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower().translate(_FTS_MAP)


def fts_path(db: Path | str) -> Path:
    db = Path(db)
    return db.with_name(db.stem + ".fts5.sqlite")


def _index_stamp(con, schema: str = "main") -> dict:
    n, mx = chunk_counts(con, schema)
    return {"chunks": n, "max_id": mx}


def heading_trails(lines: list[str], levels: int = HEAD_LEVELS) -> list[tuple[int, str]]:
    """(1-based line, trail) at every markdown heading of a library file: the last `levels`
    headings still open at that line (a heading closes the ones at its level and below)."""
    stack: list[tuple[int, str]] = []
    out = []
    for i, ln in enumerate(lines, 1):
        m = HEADING_RE.match(ln)
        if not m:
            continue
        lv = len(m.group(1))
        stack = [x for x in stack if x[0] < lv] + [(lv, m.group(2).strip("# "))]
        out.append((i, " — ".join(t for _, t in stack[-levels:])[:HEAD_MAX]))
    return out


def chunk_heads(con, lib_root: Path | None = None, levels: int = HEAD_LEVELS,
                ids: list[int] | None = None) -> dict[int, str]:
    """chunk id -> head text: the book line (`header`) and, on a second line, the heading
    trail open at the chunk's first line (its own opening heading included). A library file
    that is not on disk gives the book line from the index alone. `ids`: only those chunks."""
    import bisect
    root = lib_root or data_root()
    want = None if ids is None else set(ids)
    files = {p: au for p, au in con.execute("select path, author from files")}
    if want is not None:
        keep = set()
        for k in range(0, len(ids), 900):
            part = ids[k:k + 900]
            keep |= {p for (p,) in con.execute(
                f"select distinct path from chunks where id in ({','.join('?' * len(part))})", part)}
        files = {p: au for p, au in files.items() if p in keep}
    out: dict[int, str] = {}
    for path in files:
        f = root / path
        meta, trails = {}, []
        if f.exists():
            lines = f.read_text(encoding="utf-8").split("\n")
            meta, body = read_front(lines)
            trails = [(n, t) for n, t in heading_trails(lines, levels) if n > body]
        if not meta:
            meta = {"author": json.loads(files[path] or "[]")}
        book = header(meta)
        at = [n for n, _ in trails]
        for cid, ls in con.execute("select id, line_start from chunks where path = ?", (path,)):
            if want is not None and cid not in want:
                continue
            j = bisect.bisect_right(at, ls) - 1
            out[cid] = book + ("\n" + trails[j][1] if j >= 0 else "")
    return out


def build_fts(src: Path, out: Path | None = None, log=_log, head: bool | None = None,
              lib_root: Path | None = None) -> dict:
    """Contentless FTS5 table `fts(body)` with rowid = chunk id, over the folded chunk text of
    the index `src` (opened read-only). Written to a temporary file, then renamed over `out`.
    `head` (P6.3d, None = FTS_HEAD_DEFAULT): a second column `fts(body, head)` and a stored
    table `head(id, text)`; a body-only file (`head=False`, or built before P6.3d) still works."""
    head = FTS_HEAD_DEFAULT if head is None else head
    out = fts_path(src) if out is None else Path(out)
    if out.resolve() == Path(src).resolve():
        raise SystemExit("refusing to write the FTS table into the semantic index")
    s = sqlite3.connect(ro_uri(src), uri=True)
    stamp = _index_stamp(s)
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    d = sqlite3.connect(tmp)
    d.execute("pragma journal_mode=off")
    d.execute("pragma synchronous=off")
    # columnsize=0 and detail=full as measured in P6.0k (bm25 without a stored doc length)
    cols = "body, head" if head else "body"
    d.execute(f"create virtual table fts using fts5({cols}, content='', columnsize=0, detail=full, "
              "tokenize='unicode61')")
    d.execute("create table meta(k text primary key, v text)")
    t0 = time.perf_counter()
    heads = chunk_heads(s, lib_root) if head else {}
    if head:
        d.execute("create table head(id integer primary key, text text)")
        d.executemany("insert into head values (?, ?)", sorted(heads.items()))
        log(f"fts: {len(heads)} heads, {time.perf_counter() - t0:.0f} s")
    ins = ("insert into fts(rowid, body, head) values (?, ?, ?)" if head
           else "insert into fts(rowid, body) values (?, ?)")
    batch, n = [], 0
    for cid, text in s.execute("select id, text from chunks order by id"):
        batch.append((cid, fts_fold(text), fts_fold(heads.get(cid, ""))) if head
                     else (cid, fts_fold(text)))
        n += 1
        if len(batch) == 5000:
            d.executemany(ins, batch)
            batch = []
            if n % 50000 == 0:
                log(f"fts: {n} chunks, {time.perf_counter() - t0:.0f} s")
    if batch:
        d.executemany(ins, batch)
    d.commit()
    t1 = time.perf_counter()
    d.execute("insert into fts(fts) values ('optimize')")
    meta = stamp | {"version": FTS_HEAD_VERSION if head else FTS_VERSION, "src": str(src),
                    "built_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    d.executemany("insert into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
    d.commit()
    d.close()
    s.close()
    os.replace(tmp, out)
    return meta | {"out": str(out), "insert_s": round(t1 - t0, 1),
                   "optimize_s": round(time.perf_counter() - t1, 1),
                   "mb": round(out.stat().st_size / 1e6, 1)}


class FtsMissing(RuntimeError):
    pass


_FTS_WARNED: set[str] = set()


def fts_fallback(err: Exception) -> None:
    """Warn on stderr (once per message per process) that the fts5 side runs rg instead."""
    msg = f"semsearch: {err}; falling back to rg for the lexical side"
    if msg not in _FTS_WARNED:
        _FTS_WARNED.add(msg)
        print(msg, file=sys.stderr, flush=True)


def fts_connect(db_file: str) -> sqlite3.Connection:
    """Read-only connection to the FTS file of the index `db_file`, with the index attached
    as `m`. Raises FtsMissing when the file is absent, of another version, or stale (the
    index's chunk count or largest id differ from the build)."""
    if not db_file:
        raise FtsMissing("no FTS table for an in-memory index")
    f = fts_path(db_file)
    if not f.exists():
        raise FtsMissing(f"no FTS table {f}; build it with `semsearch.py fts-index --db {db_file}`")
    c = sqlite3.connect(ro_uri(f), uri=True, check_same_thread=False)
    c.execute("attach database ? as m", (ro_uri(db_file),))
    meta = {k: json.loads(v) for k, v in c.execute("select k, v from meta")}
    now = _index_stamp(c, "m")
    if meta.get("version") not in FTS_VERSIONS or any(meta.get(k) != now[k] for k in now):
        c.close()
        raise FtsMissing(f"FTS table {f} is stale ({ {k: meta.get(k) for k in now} } vs {now}); "
                         f"rebuild it with `semsearch.py fts-index --db {db_file}`")
    return c


# ---------------------------------------------------------------- Greek/Hebrew lemmas (P7.3)
#
# `tools/lemmas.py` builds `<index>.lemmas.sqlite` (corpus forms -> lemma, from MorphGNT, the
# CLTK Morpheus table and OSHB; decision 0048) as the last step of `fts-index`. Besides the
# form table it holds `lfts(lem)`: per chunk the lemma key of every Greek and Hebrew word, so
# bm25 counts all forms of a lemma as one term (OR-ing the forms into the body query instead
# ranked grammar tables first: a rare form's idf outweighs the passage). A Greek or Hebrew
# query word with a known lemma gets a second bm25 list on `lfts`, RRF-fused with the body
# list (weight LEMMA_WEIGHT for a word lookup, LEMMA_WEIGHT_MIXED inside a longer question),
# so the exact form still ranks first and inflected forms follow.
# A lemma found in more than LEMMA_DF_MAX of the chunks (ὁ, εἰμί, αὐτός, καί) is not expanded.
# `lemma=False` turns it off; without the lemma file the search runs as before (one warning).

LEMMA_DEFAULT = True
LEMMA_DF_MAX = 0.02                # of the chunks, summed over the lemma's forms
LEMMA_MAX_FORMS = 200              # most frequent corpus forms kept per lemma (hit notes)
LEMMA_WEIGHT = 1.0                 # RRF weight of the lemma list when the query is only the word(s)
LEMMA_WEIGHT_MIXED = 0.1           # ... and inside a longer question (qrels.v2 sweep, P7.3)


def lemma_df_cap(n_chunks: int) -> float:
    """Chunks a lemma may be found in and still be expanded (small test indexes keep all)."""
    return max(DF_MIN, LEMMA_DF_MAX * n_chunks)


def lemma_expansions(db_file: str, plan: list[Term], lemma: bool | None = None) -> dict:
    """{term label: {"lemmas": [display], "gloss": [...], "forms": {folded form: lemma
    display}}} for the plan's single-word Greek and Hebrew terms whose lemma is known and not
    too common. Empty when lemma is off or the lemma file is missing or stale."""
    if not (LEMMA_DEFAULT if lemma is None else lemma) or not db_file:
        return {}
    terms = [t for t in plan if t.kind == "greek" and len(FTS_TOK.findall(fts_fold(t.label))) == 1]
    if not terms:
        return {}
    import lemmas as LM
    lm = LM.open_for(db_file)
    if lm is None:
        return {}
    n = (lm.meta.get("fts") or {}).get("chunks") or 1
    out = {}
    for t in terms:
        x = lm.expand(t.label)
        keep = [l for l in x["lemmas"] if (l.get("doc") or 0) <= lemma_df_cap(n)]
        if not keep:
            continue
        forms: dict[str, str] = {}
        for l in keep:
            for f in lm.top_forms(l["lemma"], LEMMA_MAX_FORMS):
                forms.setdefault(f, l["display"])
        out[t.label] = {"lemmas": [l["display"] for l in keep], "keys": [l["lemma"] for l in keep],
                        "gloss": [l.get("gloss") for l in keep], "forms": forms}
    return out


def lemma_weight(plan: list[Term], exp: dict) -> float:
    """LEMMA_WEIGHT when every searched term is an expanded Greek/Hebrew word (a word lookup);
    LEMMA_WEIGHT_MIXED when the query also has other words, phrases or names: in a question
    the lemma list is one cue among many (weight 1.0 there cost 0.004 nDCG@10 on qrels.v2)."""
    rest = [t for t in plan if t.kind not in ("ref", "common") and t.label not in exp]
    return LEMMA_WEIGHT_MIXED if rest else LEMMA_WEIGHT


def lemma_matches(text: str, exp: dict) -> list[dict]:
    """"matched as lemma of X": the words of a hit's text that matched through a lemma, not as
    the query's own form. [{form, lemma, query}] in text order, one per folded form."""
    if not exp:
        return []
    import lemmas as LM
    out = []
    for label, e in exp.items():
        own = {fts_fold(label)}
        for m in LM.matched_forms(text, e["forms"], skip=own):
            out.append(m | {"query": label})
    return out


def fts_match(plan: list[Term]) -> tuple[str, bool]:
    """The FTS5 MATCH string for a lexical plan: every searched term that is not a Bible
    reference becomes one folded phrase, OR-ed (common words, which rg also skips, stay out:
    an uncapped OR query has 2-3 s tails, P6.0k). Second value: a phrase or Greek term.
    """
    parts, strong = [], False
    for t in plan:
        if t.kind in ("ref", "common"):
            continue
        toks = FTS_TOK.findall(fts_fold(t.label))
        if not toks:
            continue
        parts.append('"' + " ".join(toks) + '"')
        strong |= t.kind in ("phrase", "greek")
    return " OR ".join(dict.fromkeys(parts)), strong


def lemma_search(fc, db_file: str, exp: dict, paths: list[str] | None,
                 n: int) -> list[tuple[int, float]]:
    """Chunks by bm25 on the lemma column `lfts` for the expanded terms' lemma keys (OR)."""
    import lemmas as LM
    keys = dict.fromkeys(LM.lemma_key_token(k) for e in exp.values() for k in e["keys"])
    if not keys or (paths is not None and not paths):
        return []
    if "lm" not in {r[1] for r in fc.execute("pragma database_list")}:
        fc.execute("attach database ? as lm", (ro_uri(LM.corpus_path(db_file)),))
    q = " OR ".join('"' + k + '"' for k in keys)
    sql, args = "select rowid, bm25(lfts) from lm.lfts where lfts match ?", [q]
    if paths is not None:
        sql += f" and +rowid in (select id from m.chunks where path in ({','.join('?' * len(paths))}))"
        args += list(paths)
    sql += " order by bm25(lfts) limit ?"
    return [(c, -s) for c, s in fc.execute(sql, args + [n]).fetchall()]


def bm25_search(fc, plan: list[Term], paths: list[str] | None, n: int) -> list[tuple[int, float]]:
    """Chunks by FTS5 bm25 for the plan's non-reference terms; `paths` limits the files."""
    q, _ = fts_match(plan)
    if not q or (paths is not None and not paths):
        return []
    return fts_rank(fc, q, paths, n)


def fts_rank(fc, q: str, paths: list[str] | None, n: int) -> list[tuple[int, float]]:
    """The chunks matching the FTS5 expression `q`, best bm25 first."""
    rank = f"bm25(fts, 1.0, {float(HEAD_WEIGHT)})" if fts_has_head(fc) else "bm25(fts)"
    sql, args = f"select rowid, {rank} from fts where fts match ?", [q]
    if paths is not None:
        # `+rowid`: a bare rowid IN (...) is pushed into FTS5 as one lookup per allowed chunk
        # (5-9 s with a year or genre filter); `+` keeps it a filter on the matches (6-18 ms)
        sql += f" and +rowid in (select id from m.chunks where path in ({','.join('?' * len(paths))}))"
        args += list(paths)
    sql += f" order by {rank} limit ?"
    return [(c, -s) for c, s in fc.execute(sql, args + [n]).fetchall()]


def fts_has_head(fc) -> bool:
    """The FTS file has the P6.3d `head` column (and table)."""
    r = fc.execute("select v from meta where k = 'version'").fetchone()
    return bool(r) and json.loads(r[0]) == FTS_HEAD_VERSION


def heads_for(con, ids: list[int]) -> dict[int, str]:
    """Stored head texts of chunks from the FTS file's `head` table; {} without one."""
    try:
        fc = fts_connect(_db_file(con))
    except FtsMissing:
        return {}
    try:
        if not fts_has_head(fc) or not ids:
            return {}
        ph = ",".join("?" * len(ids))
        return dict(fc.execute(f"select id, text from head where id in ({ph})", ids))
    finally:
        fc.close()


def lexical_fts(con, plan: list[Term], flt: Filters, n: int, timing: dict | None = None,
                fc=None, paths: list[str] | None | bool = False,
                lemma: bool | None = None) -> list[tuple[int, float]]:
    """The fts5 lexical leg: bm25 over the words, phrases, names and Greek terms. A query
    with a Bible reference also scores the chunks citing it by the terms they hold (the verse
    index and FTS5 since P8.5x, `ref_index_lex`; rg on the whole plan with REF_LEX "rg" or
    without a verse index) and RRF-fuses that list with the bm25 list, equal weights, as
    measured in P6.0k: rg on the reference terms alone lost 0.025 nDCG@10 on qrels.v2 (P6.3).
    Greek and Hebrew terms are expanded to their lemma's forms (P7.3) unless `lemma` is False."""
    if paths is False:
        paths = flt.paths(con)
    t0 = time.perf_counter()
    own = fc is None
    fc = fts_connect(_db_file(con)) if own else fc
    try:
        bm = bm25_search(fc, plan, paths, n)
        exp = lemma_expansions(_db_file(con), plan, lemma)
        if exp:
            t0 = _add(timing, "bm25", t0)
            try:
                lb = lemma_search(fc, _db_file(con), exp, paths, n)
            except sqlite3.Error as e:                   # a lemma file of an older layout
                lb = []
                fts_fallback(FtsMissing(f"lemma search failed ({e})"))
            if lb:
                bm = rrf([bm, lb], n, weights=[1.0, lemma_weight(plan, exp)]) if bm else lb
            t0 = _add(timing, "lemma", t0)
    finally:
        if own:
            fc.close()
    t0 = _add(timing, "bm25", t0)
    rg = []
    if any(t.kind == "ref" for t in plan) and REF_LEX != "rg":
        try:
            rg = ref_index_lex(con, plan, flt, n, implicit=REF_LEX == "index+implicit")
        except RefIndexMissing as e:                     # no verse index: rg as before
            if str(e) not in _REF_WARNED:
                _REF_WARNED.add(str(e))
                print(f"semsearch: {e}; rg for the reference", file=sys.stderr)
            rg = None
        if rg is not None:
            _add(timing, "refidx", t0)
            return rrf([rg, bm], 2 * n) if rg and bm else (rg or bm)
        rg = []
    if any(t.kind == "ref" for t in plan):
        files = lexical_files(con, plan, flt)
        if files:
            found = lexical_grep(plan, files)
            t0 = _add(timing, "rg", t0)
            rg = lexical_score(con, plan, found, n)
            _add(timing, "rg_score", t0)
    if rg and bm:
        return rrf([rg, bm], 2 * n)
    return rg or bm


# P8.5x: the reference side without rg. rg ran the whole plan over the library files for a
# question with a Bible reference and scored each chunk by the idf of the terms it holds
# (`lexical_score`); its value is the conjunction "cites the verse AND holds the words". Here
# the chunks citing the verse come from the verse index (`<index>.refs.sqlite`, explicit
# references; "index+implicit", the default, also takes the bare "v. 45" ones) and the terms they
# hold from FTS5, scored the same way. On qrels.v7 (140 questions) against rg: hybrid nDCG@10
# +0.007 [-0.001, +0.015], rerank +0.001 [-0.006, +0.007], hybrid p50 0.47 to 0.16 s (decision
# 0091). REF_LEX "rg" (BIBLICA_REF_LEX=rg) keeps rg; a missing or stale verse index falls back
# to rg with one stderr line per process.
REF_LEX = os.environ.get("BIBLICA_REF_LEX", "index+implicit")
_REF_WARNED: set[str] = set()
REF_MAX = 20000                    # chunks citing one span at most (Mk 16:8 has about 3,000)


class RefIndexMissing(Exception):
    pass


def ref_index_lex(con, plan: list[Term], flt: Filters, n: int,
                  implicit: bool = False) -> list[tuple[int, float]]:
    """`lexical_score` for a reference question from the verse index and FTS5 (see REF_LEX)."""
    vc = verse_con(_db_file(con))
    if vc is None:
        raise RefIndexMissing("no fresh verse index")
    import verse_index as VI
    refs = [t for t in plan if t.kind == "ref"]
    pats = [t for t in plan if t.kind not in ("ref", "common")]
    common = [t for t in plan if t.kind == "common"]
    hits: dict[int, set[int]] = {}
    nterm = len(refs)
    rdf = []
    for j, t in enumerate(refs):
        sp = t.span or VI.query_span(t.label)
        got = []
        if sp:
            a, z = sp
            got = list(dict.fromkeys(c for (c,) in VI.overlapping(
                vc, "verses", a, z, cols="chunk_id", where="" if implicit else " and implicit = 0")))[:REF_MAX]
        rdf.append(len(got))                              # the reference's df: chunks citing it
        for cid in got:
            hits.setdefault(cid, set()).add(j)
    if not hits:
        return []
    ok = flt.paths(con)
    if ok is not None:
        ok = set(ok)
        ids = list(hits)
        path = {}
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            path.update(con.execute(f"select id, path from chunks where id in ({','.join('?' * len(part))})", part))
        hits = {c: s for c, s in hits.items() if path.get(c) in ok}
        if not hits:
            return []
    fc = fts_connect(_db_file(con))
    try:
        def holding(t: Term, ids) -> list[int]:
            q, _ = fts_match([Term(t.label, t.rx, "word")])
            if not q:
                return []
            return [c for (c,) in fc.execute("select rowid from fts where fts match ? and "
                                             "+rowid in (select value from json_each(?))", (q, json.dumps(ids)))]
        cand = sorted(hits)
        for j, t in enumerate(pats, start=nterm):
            for cid in holding(t, cand):
                hits[cid].add(j)
        smp = chunk_sample(con)
        s = smp["n"]
        idf = [math.log(1 + s / (d + 0.5)) for d in rdf] + [math.log(1 + s / (est_df(con, t, smp) + 0.5)) for t in pats]
        scored = sorted(((cid, sum(idf[j] for j in js)) for cid, js in hits.items()), key=lambda x: (-x[1], x[0]))
        if common:                   # as in lexical_score: common words re-rank the best chunks
            top = scored[:RESCORE]
            ids = [c for c, _ in top]
            add = dict.fromkeys(ids, 0.0)
            for t in common:
                w = math.log(1 + s / (est_df(con, t, smp) + 0.5))
                for cid in holding(t, ids):
                    add[cid] += w
            top = [(c, x + add[c]) for c, x in top]
            scored = sorted(top, key=lambda x: (-x[1], x[0])) + scored[RESCORE:]
    finally:
        fc.close()
    return scored[:n]


QCACHE_MAX = 512                   # query vectors kept per embedder (P6.0h)


def query_vector(emb, query: str):
    """The query's embedding, from a small LRU cache kept on the embedder (a repeated or
    re-ranked query skips the encode). An embedder that takes no attributes is not cached."""
    from collections import OrderedDict
    cache = getattr(emb, "_qcache", None)
    if cache is None:
        cache = OrderedDict()
        try:
            emb._qcache = cache
        except AttributeError:
            return emb.encode([query])[0]
    if query in cache:
        cache.move_to_end(query)
        return cache[query]
    v = emb.encode([query])[0]
    cache[query] = v
    while len(cache) > QCACHE_MAX:
        cache.popitem(last=False)
    return v


def clear_query_cache(emb) -> None:
    c = getattr(emb, "_qcache", None)
    if c is not None:
        c.clear()


PARALLEL = True                    # hybrid: rg in a thread while the semantic side runs


def _add(timing: dict | None, stage: str, t0: float) -> float:
    t = time.perf_counter()
    if timing is not None:
        timing[stage] = timing.get(stage, 0.0) + t - t0
    return t


def run_search(con, emb, query: str, k: int, flt: Filters, mode: str, pool: int = 100,
               reranker=None, timing: dict | None = None, parallel: bool | None = None,
               lex: str | None = None, lemma: bool | None = None, router: bool | None = None,
               rerank_depth: int | None = None, rerank_head: bool | None = None):
    """mode semantic | rg | bm25 | hybrid | rerank (hybrid, then the first RERANK_DEPTH chunks
    re-ordered by the cross-encoder; `reranker` defaults to a shared lazy `Reranker`).

    `lex` picks the hybrid's lexical side: "fts5" (default since P6.3c, decision 0038: FTS5
    bm25 on folded text, references still by rg; needs `fts-index`, else falls back to rg
    with a stderr warning) or "rg" (decision 0031). Mode `bm25` is the fts5 lexical leg alone
    (rg mode when the table is missing or stale).

    `timing`, when given, receives seconds per stage (P6.0h): plan (query terms, df, named
    books), encode, knn, knn_named, rg (rg processes, wall), rg_score (lines to chunks),
    rg_wait (time the semantic side waited for the rg side), fuse, rerank, total. In hybrid
    the rg side runs in a thread while the query is encoded and the KNN runs (`parallel`,
    default PARALLEL; an in-memory index stays serial); the ranking is the same either way.
    The fts5 side adds the stage bm25 (and lemma, P7.3: Greek and Hebrew words expanded to
    every corpus form of their lemma; `lemma=False` turns it off, None = LEMMA_DEFAULT).

    `router` (P6.3b, decision 0065; None = ROUTER_DEFAULT): the hybrid picks its fusion knobs
    from the query's class (`route`, ROUTER); False gives the fusion of decision 0031 + P6.3c.
    Stage verse: the router's verse-index lookups."""
    t_start = time.perf_counter()
    lex = lex or LEX_DEFAULT
    if lex not in LEX_CHOICES:
        raise ValueError(f"lex must be one of {LEX_CHOICES}")
    if mode in ("semantic", "hybrid", "rerank"):
        query = restore_marks(con, query)
    if mode == "rerank":
        depth = rerank_depth or RERANK_DEPTH
        ranked = run_search(con, emb, query, max(k, depth), flt, "hybrid", pool,
                            timing=timing, parallel=parallel, lex=lex, lemma=lemma, router=router)
        t0 = time.perf_counter()
        out = rerank(con, reranker or default_reranker(), query, ranked, depth, rerank_head)[:k]
        _add(timing, "rerank", t0)
        if timing is not None:
            timing["total"] = time.perf_counter() - t_start
        return out
    if mode == "semantic":
        t0 = time.perf_counter()
        qv = query_vector(emb, query)
        t0 = _add(timing, "encode", t0)
        out = semantic(con, emb, query, k, flt, qv=qv)
        _add(timing, "knn", t0)
    elif mode == "rg":
        t0 = time.perf_counter()
        plan = exact_plan(lexical_plan(con, query, flt))
        _add(timing, "plan", t0)
        out = lexical(con, query, k, flt, plan=plan, timing=timing)
    elif mode == "bm25":
        t0 = time.perf_counter()
        plan = lexical_plan(con, query, flt)
        _add(timing, "plan", t0)
        try:
            out = lexical_fts(con, plan, flt, k, timing, lemma=lemma)[:k] if plan else []
        except FtsMissing as e:                          # P6.3c: never fail, run rg instead
            fts_fallback(e)
            out = lexical(con, query, k, flt, plan=plan, timing=timing)
    else:
        out = _hybrid(con, emb, query, max(pool, k), k, flt, timing,
                      PARALLEL if parallel is None else parallel, lex, lemma,
                      ROUTER_DEFAULT if router is None else router)
    if timing is not None:
        timing["total"] = time.perf_counter() - t_start
    return out


def _db_file(con) -> str:
    return next((r[2] for r in con.execute("pragma database_list") if r[1] == "main"), "") or ""


def _hybrid(con, emb, query: str, n: int, k: int, flt: Filters, timing: dict | None,
            parallel: bool, lex_kind: str = "rg", lemma: bool | None = None,
            router: bool = False) -> list[tuple[int, float]]:
    t0 = time.perf_counter()
    plan = lexical_plan(con, query, flt)
    foreign = foreign_query(query, flt)
    knobs = ROUTER.get(route(plan, foreign), {}) if router else {}
    skip_lex = knobs.get("weak", 0.5) == 0 and lexical_strength(plan) == "weak"
    files = lexical_files(con, plan, flt) if plan and not foreign and not skip_lex else []
    paths = named_paths(con, query, flt)
    author = bool(paths) and named_author(con, query, flt)
    fpaths = flt.paths(con) if files and lex_kind == "fts5" else None
    db = _db_file(con) if files and parallel else ""
    t0 = _add(timing, "plan", t0)
    lt: dict = {}

    def lex_side(c) -> list[tuple[int, float]]:
        if lex_kind == "fts5":
            try:
                return lexical_fts(c, plan, flt, n, lt, paths=fpaths, lemma=lemma)
            except FtsMissing as e:                      # P6.3c: never fail, run rg instead
                fts_fallback(e)
        t = time.perf_counter()
        found = lexical_grep(plan, files)
        t = _add(lt, "rg", t)
        out = lexical_score(c, plan, found, n)
        _add(lt, "rg_score", t)
        return out

    def lex_thread() -> list[tuple[int, float]]:
        # its own read-only connection: a sqlite3 connection is not shared across threads
        c = sqlite3.connect(ro_uri(db), uri=True)
        try:
            return lex_side(c)
        finally:
            c.close()

    fut = ex = vfut = vex = None
    want_verse = router and any(knobs.get(x) for x in ("verse", "passage")) and any(t.kind == "ref" for t in plan)
    if want_verse and parallel and _db_file(con):
        from concurrent.futures import ThreadPoolExecutor
        vdb = _db_file(con)

        def verse_thread():
            c = sqlite3.connect(ro_uri(vdb), uri=True)
            try:
                return verse_legs(c, plan, flt, n, knobs)
            finally:
                c.close()
        vex = ThreadPoolExecutor(1)
        vfut = vex.submit(verse_thread)                  # verse-index lookups while the KNN runs
    lex: list[tuple[int, float]] = []
    if db:
        from concurrent.futures import ThreadPoolExecutor
        ex = ThreadPoolExecutor(1)
        fut = ex.submit(lex_thread)                      # rg + scoring while the query is encoded
    elif files:
        lex = lex_side(con)
        t0 = time.perf_counter()
    qv = query_vector(emb, query)
    t0 = _add(timing, "encode", t0)
    sem = semantic(con, emb, query, n, flt, qv=qv)
    t0 = _add(timing, "knn", t0)
    named = semantic(con, emb, query, n, flt, qv=qv, paths=paths) if paths else None
    t0 = _add(timing, "knn_named", t0)
    if fut is not None:
        try:
            lex = fut.result()
        finally:
            ex.shutdown()
        t0 = _add(timing, "rg_wait", t0)
    if timing is not None:
        for st_, v in lt.items():
            timing[st_] = timing.get(st_, 0.0) + v
    asked, vi = k, vietnamese(query)
    if vi:
        k = max(k, n)           # the whole list, so that vi_order has the Vietnamese passages
    if not router:
        out = fuse(lex, sem, k, lexical_strength(plan), foreign, named, author)
    else:
        if vfut is not None:
            try:
                extra = vfut.result()
            finally:
                vex.shutdown()
        else:
            extra = verse_legs(con, plan, flt, n, knobs) if want_verse else []
        t0 = _add(timing, "verse", t0)
        out = fuse_routed(lex, sem, k, lexical_strength(plan), foreign, named, knobs, extra, author)
    if vi:
        out = vi_order(con, query, flt, out, asked)
    _add(timing, "fuse", t0)
    return out


def fmt_hit(con, cid: int, score: float) -> str:
    path, ls, pdf, pr, text = con.execute(
        "select path, line_start, pdf_start, printed_start, text from chunks where id = ?",
        (cid,)).fetchone()
    snip = re.sub(r"\s+", " ", text)[:160]
    page = f"p. {pr or '?'} (pdf {pdf})" if pdf else "no page"
    return f"{path}:{ls} | {page} | {score:.3f} | {snip}"


# ---------------------------------------------------------------- eval

def chunk_hits(con, cid: int) -> tuple[str, set[int]]:
    book, pages = con.execute("select book_id, pages from chunks where id = ?", (cid,)).fetchone()
    return book, {p for p, _ in json.loads(pages)}


def score_question(q: dict, ranked: list[int], con, k: int, books: set[str]) -> dict | None:
    """README 'Scoring': hit when same book_id and the chunk's pages hold pdf_page; recall@k
    weights relevance 2 as 1 and 1 as 0.5, over min(n, k) entries. Only expected entries in
    indexed `books` count (a partial index)."""
    exp = [e for e in q["expected"] if e["book_id"] in books]
    if not exp:
        return None
    w = {(e["book_id"], int(e["pdf_page"])): (1.0 if e.get("relevance") == 2 else 0.5) for e in exp}
    denom = sum(sorted(w.values(), reverse=True)[:min(len(w), k)])
    got, first = set(), None
    for rank, cid in enumerate(ranked[:k], 1):
        b, pages = chunk_hits(con, cid)
        hit = {key for key in w if key[0] == b and key[1] in pages}
        if hit and first is None:
            first = rank
        got |= hit
    return {"recall": sum(w[x] for x in got) / denom, "mrr": 1.0 / first if first else 0.0,
            "hit": 1.0 if got else 0.0}


def q_filters(q: dict) -> Filters:
    f = q.get("filters") or {}
    yr = None
    if f.get("year_from") or f.get("year_to"):
        yr = f"{f.get('year_from') or ''}-{f.get('year_to') or ''}"
    return Filters(lang=f.get("lang"), author=f.get("author"), year=yr)


# ---------------------------------------------------------------- commands

def pick_files(a) -> list[Path]:
    files = [Path(f) for f in a.files]
    if a.book_id:
        want = set(a.book_id)
        files += [p for p in LS.lib_files(ROOT / "library") if LS.front(p).get("book_id") in want]
    if a.all:
        files = LS.lib_files(ROOT / "library")
    out, seen = [], set()
    for f in files:
        if f.suffix == ".md" and f.name != "INDEX.md" and f not in seen:
            seen.add(f)
            out.append(f)
    return out


def cmd_index(a) -> int:
    files = pick_files(a)
    if not files and not a.prune:
        raise SystemExit("no files (give FILES, --book-id or --all)")
    emb = LazyEmbedder(a.device, a.fp16, a.threads)
    con = connect(a.db)
    check_model(con, emb)
    t0 = time.perf_counter()
    st = index_files(con, files, emb, a.batch, reembed_over=a.reembed_over)
    if a.all or a.prune:
        present = {rel(p) for p in LS.lib_files(ROOT / "library")}
        st["dropped"] += prune(con, present)
    st["wall_s"] = round(time.perf_counter() - t0, 1)
    st["chunks_per_s"] = round(st["embedded"] / st["embed_s"], 2) if st["embed_s"] else None
    st["device"] = f"{emb.device} {emb.dtype}"
    print(json.dumps(st))
    return 0


def cmd_drop(a) -> int:
    """Remove named library paths from an index (add_books, books deleted from the folders;
    run on a staged copy, then the side files are updated by tools/index_update.py)."""
    if not Path(a.db).exists():
        raise SystemExit(f"no index at {a.db}")
    con = connect(a.db)
    st = drop_paths(con, a.paths)
    con.close()
    print(json.dumps(st))
    return 0


def cmd_vecq_index(a) -> int:
    print(json.dumps(build_vecq(a.db, a.out)))
    return 0


def strip_vec(src: Path | str, dst: Path | str, log=_log) -> dict:
    """P8.31: a copy of index `src` without the float32 sqlite-vec table `vec` (and its shadow
    tables): `vacuum into` `dst`, drop `vec`, vacuum (as tools/experiments/p85v_strip.py, P8.5v).
    Refuses unless `src`'s `.vecq` file is current and holds a vector for every chunk, since
    that file becomes the only copy of the vectors. `src` is only read; the side files are not
    copied (put them next to `dst` under its name)."""
    src, dst = Path(src), Path(dst)
    if dst.exists() or dst.resolve() == src.resolve():
        raise SystemExit(f"{dst} exists (or is the source): give a new file")
    import sqlite_vec
    t0 = time.time()                    # wall clock: minutes of disk work
    c = sqlite3.connect(ro_uri(src), uri=True)
    c.enable_load_extension(True)
    sqlite_vec.load(c)
    c.enable_load_extension(False)
    try:
        if not has_f32(c):
            raise SystemExit(f"{src} has no `vec` table")
        f = vecq_path(src)
        if not f.exists():
            raise SystemExit(f"no {f.name} next to {src}: build it first (`semsearch.py vecq-index`)")
        q = sqlite3.connect(ro_uri(f), uri=True)
        try:
            m = {k: json.loads(v) for k, v in q.execute("select k, v from meta")}
        finally:
            q.close()
        now = _index_stamp(c)
        if m.get("version") != VECQ_VERSION or any(m.get(k) != v for k, v in now.items()):
            raise SystemExit(f"{f.name} is stale or of another version ({m.get('chunks')} chunks, "
                             f"index {now['chunks']}): rebuild it first")
        c.execute("attach database ? as q", (ro_uri(f),))
        miss = c.execute("select count(*) from chunks c where not exists "
                         "(select 1 from q.f16 f where f.id = c.id)").fetchone()[0]
        if miss:
            raise SystemExit(f"{miss} chunks have no fp16 vector in {f.name}: rebuild it first")
        c.execute("detach database q")
        before = src.stat().st_size
        tmp = dst.with_name(dst.name + ".tmp")
        tmp.unlink(missing_ok=True)
        c.execute("vacuum into ?", (str(tmp),))
    finally:
        c.close()
    d = sqlite3.connect(tmp)
    try:
        d.enable_load_extension(True)
        sqlite_vec.load(d)
        d.enable_load_extension(False)
        d.execute("drop table vec")
        d.commit()
        d.execute("vacuum")
        left = [n for (n,) in d.execute("select name from sqlite_master where name like 'vec%'")]
        ok = d.execute("pragma quick_check").fetchone()[0]
    finally:
        d.close()
    if left or ok != "ok":
        raise SystemExit(f"strip failed: tables {left}, quick_check {ok}; {tmp} kept")
    os.replace(tmp, dst)
    return {"src": str(src), "dst": str(dst), "src_mb": round(before / 1e6, 1),
            "dst_mb": round(dst.stat().st_size / 1e6, 1), "chunks": now["chunks"],
            "s": round(time.time() - t0, 1)}


def cmd_strip_vec(a) -> int:
    print(json.dumps(strip_vec(a.src, a.dst)))
    return 0


def cmd_fts_index(a) -> int:
    print(json.dumps(build_fts(a.db, a.out, head=not getattr(a, "no_head", False))))
    if a.out is None:
        print(json.dumps(build_vecq(a.db)))                  # P6.4c: the fast-KNN copies
    if a.out is None and not getattr(a, "no_lemmas", False):
        print(json.dumps(build_lemmas(a.db), ensure_ascii=False))
    return 0


def build_lemmas(db: Path | str) -> dict:
    """P7.3: `<index>.lemmas.sqlite` from the fresh FTS table (lemmas.py `corpus`, ~3 s);
    builds the lemma map first when only the downloads are there. Never fails the FTS build."""
    import lemmas as LM
    try:
        if not LM.LEMMA_DB.exists():
            if not all((LM.RAW / s["file"]).exists() for s in LM.SOURCES):
                return {"lemmas": "skipped: run `uv run tools/lemmas.py fetch` first"}
            LM.build()
        return LM.build_corpus(db)
    except Exception as e:                               # the FTS table is still good
        return {"lemmas": f"failed: {e}"}


def cmd_search(a) -> int:
    con = connect(a.db)
    flt = Filters(a.gospel, a.lang, a.author, a.year, a.genre)
    emb = None if a.mode in ("rg", "bm25") else LazyEmbedder(a.device, a.fp16, a.threads)
    exp = lemma_expansions(str(a.db), lexical_plan(con, a.query, flt), a.lemma)
    for w, e in exp.items():
        print(f"# {w}: lemma {', '.join(e['lemmas'])}, {len(e['forms'])} corpus forms")
    for cid, s in run_search(con, emb, a.query, a.k, flt, a.mode, lex=a.lex, lemma=a.lemma,
                             router=a.router):
        print(fmt_hit(con, cid, s))
        if exp:
            (text,) = con.execute("select text from chunks where id = ?", (cid,)).fetchone()
            for m in lemma_matches(text, exp):
                print(f"    matched {m['form']} as lemma of {m['lemma']}")
    return 0


def eval_mode(m: str, router: bool | None = None) -> tuple[str, dict]:
    """An eval arm: a mode with options after colons, so arms can be compared in one run
    (timings interleaved per question): `hybrid:norouter`, `rerank:d50`, `rerank:d50:norouter`,
    `hybrid:exactknn` (P6.4c: the exact vec0 KNN instead of the binary copies); P6.3d:
    `rerank:rhead` (head before the chunk), `hybrid:hw2` (head column bm25 weight),
    `hybrid:wlex0.5` (lexical list kept for words-only queries at that weight)."""
    base, *opt = m.split(":")
    out: dict = {"router": router}
    for o in opt:
        if o == "norouter":
            out["router"] = False
        elif o == "router":
            out["router"] = True
        elif o in ("exactknn", "binknn"):
            out["knn"] = o[:-3]
        elif re.fullmatch(r"d\d+", o):
            out["rerank_depth"] = int(o[1:])
        elif o == "rhead":                                 # P6.3d: head before the reranked chunk
            out["rerank_head"] = True
        elif re.fullmatch(r"hw[\d.]+", o):                 # P6.3d: bm25 weight of the head column
            out.setdefault("globals", {})["HEAD_WEIGHT"] = float(o[2:])
        elif o in ("refrg", "refidx", "refimpl"):           # P8.5x: reference side by rg or the indexes
            out.setdefault("globals", {})["REF_LEX"] = {"refrg": "rg", "refidx": "index",
                                                        "refimpl": "index+implicit"}[o]
        elif re.fullmatch(r"wlex[\d.]+", o):               # P6.3d: words-only lexical weight
            out.setdefault("globals", {})["ROUTER"] = ROUTER | {"words": ROUTER["words"] | {"weak": float(o[4:])}}
        else:
            raise SystemExit(f"unknown eval option {o!r} in {m!r}")
    return base, out


def cmd_eval(a) -> int:
    if not (data_root() / "library").is_dir():
        # P6.3b: in a worktree without library/ the rg side and the named-book titles are empty
        # and the hybrid scores 0.796 instead of 0.816 with no error (case eval-without-library)
        print(f"warning: no library/ under {data_root()}: rg side and named books will be empty; "
              f"set BIBLICA_DATA", file=sys.stderr)
    con = connect(a.db)
    books = {b for (b,) in con.execute("select distinct book_id from files")}
    qs = [json.loads(l) for l in Path(a.questions).read_text(encoding="utf-8").splitlines() if l.strip()]
    qs = [q for q in qs if any(e["book_id"] in books for e in q["expected"])]
    emb = LazyEmbedder(a.device, a.fp16, a.threads)
    parallel = not a.serial
    if a.warm:                                   # load the models before the clock starts
        emb.encode(["warm up"])
        if any(m.split(":")[0] == "rerank" for m in a.modes):
            default_reranker().score("warm up", ["warm up"])
    res = {m: [] for m in a.modes}
    rows = []
    t = {m: 0.0 for m in a.modes}
    stages = {m: {} for m in a.modes}            # mode -> stage -> [seconds per run]
    for q in qs:
        flt = q_filters(q)
        row = {"id": q["id"], "lang": q["question_lang"], "kind": q["kind"]}
        order = list(a.modes)
        if a.alternate and len(rows) % 2:            # P6.3b: the first arm of a question runs colder
            order.reverse()
        for m in order:
            base_m, opts = eval_mode(m, a.router)
            global KNN_DEFAULT
            knn_was = KNN_DEFAULT
            KNN_DEFAULT = opts.pop("knn", knn_was)
            gl = opts.pop("globals", {})
            g_was = {x: globals()[x] for x in gl}
            globals().update(gl)
            runs = []
            for _ in range(max(1, a.repeat)):
                clear_query_cache(emb)           # every run encodes its query (honest timing)
                tm: dict = {}
                t0 = time.perf_counter()
                ranked = [c for c, _ in run_search(con, emb, q["question"], a.k, flt, base_m,
                                                   timing=tm, parallel=parallel, lex=a.lex,
                                                   lemma=a.lemma, **opts)]
                dt = time.perf_counter() - t0
                t[m] += dt
                for st_, v in tm.items():
                    stages[m].setdefault(st_, []).append(v)
                runs.append((dt, ranked, tm))
            KNN_DEFAULT = knn_was
            globals().update(g_was)
            if any(r[1] != runs[0][1] for r in runs):
                print(f"warning: {q['id']} {m}: ranking changed between repeats", file=sys.stderr)
            s = score_question(q, runs[0][1], con, a.k, books)
            res[m].append(s)
            row[m] = s | {"s": [round(r[0], 3) for r in runs] if a.repeat > 1 else round(runs[0][0], 3),
                          "stages": {k_: round(v, 4) for k_, v in runs[-1][2].items()}}
            if a.ranks:
                row[m]["ranked"] = runs[0][1]
        rows.append(row)
    print(f"{len(qs)} questions with an expected book in the index ({len(books)} books), k = {a.k}, "
          f"{'serial' if a.serial else 'parallel'} hybrid, lexical side {a.lex}, "
          f"{max(1, a.repeat)} run(s) per question")
    print(f"| mode | recall@{a.k} | MRR | hit@{a.k} | s/query | p50 s | p95 s |")
    print("|---|---|---|---|---|---|---|")
    summary = {}

    def pct(xs, f):
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(f * len(xs)))] if xs else 0.0

    for m in a.modes:
        ss = res[m]
        n = len(ss) or 1
        summary[m] = {x: round(sum(s[x] for s in ss) / n, 3) for x in ("recall", "mrr", "hit")}
        ts = stages[m].get("total", [])
        p50, p95 = round(pct(ts, 0.5), 3), round(pct(ts, 0.95), 3)
        nr = n * max(1, a.repeat)
        summary[m] |= {"s_mean": round(t[m] / nr, 3), "s_p50": p50, "s_p95": p95,
                       "stages": {st_: {"p50": round(pct(v, 0.5), 4), "p95": round(pct(v, 0.95), 4)}
                                  for st_, v in stages[m].items()}}
        print(f"| {m} | {summary[m]['recall']:.3f} | {summary[m]['mrr']:.3f} | "
              f"{summary[m]['hit']:.3f} | {t[m] / nr:.2f} | {p50:.2f} | {p95:.2f} |")
    order = ["plan", "encode", "knn", "knn_named", "bm25", "rg", "rg_wait", "rg_score", "fuse", "rerank", "total"]
    print("\nper stage, seconds p50 / p95 (rg is wall time of the rg processes; in parallel "
          "hybrid it overlaps encode + knn, rg_wait is what was left to wait for)")
    print("| mode | " + " | ".join(order) + " |")
    print("|---|" + "---|" * len(order))
    for m in a.modes:
        sg = summary[m]["stages"]
        print(f"| {m} | " + " | ".join(f"{sg[x]['p50']:.3f} / {sg[x]['p95']:.3f}" if x in sg else "–"
                                       for x in order) + " |")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"summary": summary, "questions": rows}, indent=1))
    return 0


def verify_index(con, lib: Path) -> dict:
    """Every word of every library file against the index, read only: files with no row, rows with
    no file, files whose chunks do not hold the file's words in order (`lost`; a file changed
    since it was indexed shows here too, `stale` says so), and the chunks over the size limit."""
    out: dict = {"files": 0, "chunks": 0, "not_indexed": [], "no_file": [], "lost": [], "stale": [],
                 "chunks_over_max": 0, "largest_chunk": 0}
    have = {LS.path_key(p): (p, k) for p, k in con.execute("select path, key from files")}
    for f in LS.lib_files(lib):
        r = "library/" + f.relative_to(lib).as_posix()
        out["files"] += 1
        p, key = have.pop(LS.path_key(r), None) or have.pop(LS.path_key(f.as_posix()), (None, None))
        if p is None:
            out["not_indexed"].append(r)
            continue
        lines = f.read_text(encoding="utf-8").split("\n")
        meta, body = read_front(lines)
        rows = con.execute("select text, tokens from chunks where path = ? order by line_start", (p,)).fetchall()
        out["chunks"] += len(rows)
        out["chunks_over_max"] += sum(t > TMAX for _, t in rows)
        out["largest_chunk"] = max([out["largest_chunk"]] + [t for _, t in rows])
        if key != file_key(f, meta):
            out["stale"].append(r)
        bad = words_differ(indexed_words(lines, body), [w for t, _ in rows for w in t.split()])
        if bad:
            out["lost"].append({"path": r, "why": bad})
    out["no_file"] = sorted(p for p, _ in have.values())
    return out


def cmd_verify(a) -> int:
    """Exit 1 when a library file is not whole in the index."""
    con = sqlite3.connect(ro_uri(a.db), uri=True)
    try:
        res = verify_index(con, a.library)
    finally:
        con.close()
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 1 if res["lost"] or res["not_indexed"] or res["no_file"] else 0


def cmd_chunks(a) -> int:
    meta, chunks = chunk_file(Path(a.file))
    for c in chunks:
        pg = ",".join(f"{p}/{x or '-'}" for p, x in c.pages)
        print(f"{c.line_start}-{c.line_end} tok={c.tokens} pages={pg} | {c.text[:100]!r}")
    print(f"# {len(chunks)} chunks, {header(meta)}", file=sys.stderr)
    return 0


def cmd_stats(a) -> int:
    con = connect(a.db)
    n = con.execute("select count(*) from chunks").fetchone()[0]
    nf = con.execute("select count(*) from files").fetchone()[0]
    toks = sorted(t for (t,) in con.execute("select tokens from chunks"))
    size = a.db.stat().st_size
    q = lambda f: toks[int(f * (len(toks) - 1))] if toks else 0  # noqa: E731
    inside = sum(1 for t in toks if TMIN <= t <= TMAX)
    print(json.dumps({"files": nf, "chunks": n, "db_mb": round(size / 1e6, 1),
                      "mb_per_1k_chunks": round(size / 1e6 / max(n, 1) * 1000, 2),
                      "tokens_p10_p50_p90": [q(.1), q(.5), q(.9)],
                      "share_300_600": round(inside / max(n, 1), 3),
                      "meta": dict(con.execute("select k, v from meta"))}))
    return 0


def cmd_precision(a) -> int:
    """MPS fp16 vs CPU fp32 (reference) on `n` indexed chunks and the eval questions."""
    import numpy as np
    con = connect(a.db)
    texts = [t for (t,) in con.execute("select text from chunks order by id limit ?", (a.n,))]
    qs = [json.loads(l)["question"] for l in QUESTIONS.read_text(encoding="utf-8").splitlines()[:a.q]]
    out = {}
    ref = Embedder("cpu", False, a.threads)
    t0 = time.perf_counter()
    R = ref.encode(texts, a.batch)
    out["cpu_fp32_chunks_per_s"] = round(len(texts) / (time.perf_counter() - t0), 2)
    RQ = ref.encode(qs, a.batch)
    del ref
    for dev, fp16 in (("mps", True), ("mps", False)):
        e = Embedder(dev, fp16, a.threads)
        e.encode(texts[:4], a.batch)                       # warm-up
        t0 = time.perf_counter()
        X = e.encode(texts, a.batch)
        rate = len(texts) / (time.perf_counter() - t0)
        XQ = e.encode(qs, a.batch)
        cos = (R * X).sum(1)
        top_ref = np.argsort(-(RQ @ R.T), axis=1)[:, :10]
        top_x = np.argsort(-(XQ @ X.T), axis=1)[:, :10]
        overlap = np.mean([len(set(a_) & set(b_)) / 10 for a_, b_ in zip(top_ref, top_x)])
        out[f"{dev}_{e.dtype}"] = {"chunks_per_s": round(rate, 2), "cos_min": round(float(cos.min()), 5),
                                   "cos_median": round(float(np.median(cos)), 5),
                                   "top10_overlap": round(float(overlap), 3)}
        del e
    print(json.dumps(out, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def model_args(s):
        s.add_argument("--db", type=Path, default=DEFAULT_DB)
        s.add_argument("--device", default="auto", choices=["auto", "mps", "cpu"])
        s.add_argument("--fp16", action=argparse.BooleanOptionalAction, default=None,
                       help="default: fp16 on MPS, fp32 on CPU")
        s.add_argument("--threads", type=int, default=2)
        s.add_argument("--batch", type=int, default=8)

    i = sub.add_parser("index")
    i.add_argument("files", nargs="*")
    i.add_argument("--book-id", action="append")
    i.add_argument("--all", action="store_true", help="every library file; drops removed files")
    i.add_argument("--prune", action="store_true", help="drop chunks of files no longer on disk")
    i.add_argument("--reembed-over", type=int, metavar="TOKENS",
                   help="also embed anew the chunks of more estimated tokens than this (600 finds most "
                        "vectors that cover only their start, not dense text under 600; run once, then "
                        "update the FTS and verse files)")
    model_args(i)
    dr = sub.add_parser("drop", help="delete these library paths' chunks, vectors and file rows")
    dr.add_argument("paths", nargs="+", help="index paths, e.g. 'library/Commentari - Marco/X.pdf.md'")
    dr.add_argument("--db", type=Path, default=DEFAULT_DB)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=20)
    s.add_argument("--gospel")
    s.add_argument("--lang")
    s.add_argument("--author")
    s.add_argument("--year", help="1980 or 1980-1999")
    s.add_argument("--genre", help="front matter genre, e.g. patristic (Fathers), translator; comma = any")
    s.add_argument("--mode", default="hybrid", choices=["semantic", "rg", "bm25", "hybrid", "rerank"])
    s.add_argument("--lex", default=LEX_DEFAULT, choices=LEX_CHOICES,
                   help="hybrid lexical side: fts5 (default, P6.3c; falls back to rg without a fresh fts-index) or rg")
    s.add_argument("--lemma", action=argparse.BooleanOptionalAction, default=None,
                   help="expand Greek/Hebrew words to every corpus form of their lemma (P7.3; default on)")
    s.add_argument("--router", action=argparse.BooleanOptionalAction, default=None,
                   help="hybrid: fusion knobs per query class (P6.3b; default on)")
    model_args(s)
    e = sub.add_parser("eval", aliases=["score"])
    e.add_argument("--questions", default=str(QUESTIONS))
    e.add_argument("-k", type=int, default=10)
    e.add_argument("--modes", nargs="+", default=["rg", "semantic", "hybrid"])
    e.add_argument("--out", help="per-question JSON")
    e.add_argument("--repeat", type=int, default=1, help="runs per question and mode (timing)")
    e.add_argument("--serial", action="store_true", help="hybrid: rg, then semantic (P6.0f order)")
    e.add_argument("--warm", action=argparse.BooleanOptionalAction, default=True,
                   help="load the models before timing (default on)")
    e.add_argument("--ranks", action="store_true", help="keep each question's ranked chunk ids in --out")
    e.add_argument("--lex", default=LEX_DEFAULT, choices=LEX_CHOICES,
                   help="hybrid lexical side: fts5 (default, P6.3c) or rg")
    e.add_argument("--lemma", action=argparse.BooleanOptionalAction, default=None,
                   help="expand Greek/Hebrew words to every corpus form of their lemma (P7.3; default on)")
    e.add_argument("--router", action=argparse.BooleanOptionalAction, default=None,
                   help="hybrid: fusion knobs per query class (P6.3b; default on)")
    e.add_argument("--alternate", action="store_true",
                   help="reverse the order of the modes on every other question (fair timing)")
    model_args(e)
    vq = sub.add_parser("vecq-index", help="build the fast-KNN copies <index>.vecq.sqlite (P6.4c)")
    vq.add_argument("--db", type=Path, default=DEFAULT_DB)
    vq.add_argument("--out", type=Path, help="default: next to the index")
    sv = sub.add_parser("strip-vec", help="P8.31: copy an index without its float32 `vec` table "
                        "(needs a current .vecq file)")
    sv.add_argument("--src", type=Path, default=DEFAULT_DB)
    sv.add_argument("--dst", type=Path, required=True)
    fi = sub.add_parser("fts-index", help="build the FTS5 table <index>.fts5.sqlite (P6.3)")
    fi.add_argument("--db", type=Path, default=DEFAULT_DB)
    fi.add_argument("--out", type=Path, help="default: next to the index")
    fi.add_argument("--no-head", action="store_true",
                    help="P6.3d: leave out the head column (book line + headings) and the head table")
    fi.add_argument("--no-lemmas", action="store_true",
                    help="skip the P7.3 lemma table <index>.lemmas.sqlite (built by default)")
    c = sub.add_parser("chunks")
    c.add_argument("file")
    st = sub.add_parser("stats")
    st.add_argument("--db", type=Path, default=DEFAULT_DB)
    ve = sub.add_parser("verify", help="every word of every library file is in the index, once and in order "
                        "(read only, no model); lists files that are not")
    ve.add_argument("--db", type=Path, default=DEFAULT_DB)
    ve.add_argument("--library", type=Path, default=ROOT / "library")
    p = sub.add_parser("precision")
    p.add_argument("-n", type=int, default=96)
    p.add_argument("-q", type=int, default=20)
    model_args(p)
    a = ap.parse_args(argv)
    return {"index": cmd_index, "drop": cmd_drop, "fts-index": cmd_fts_index, "vecq-index": cmd_vecq_index,
            "strip-vec": cmd_strip_vec, "search": cmd_search, "eval": cmd_eval, "score": cmd_eval, "chunks": cmd_chunks,
            "stats": cmd_stats, "verify": cmd_verify, "precision": cmd_precision}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
