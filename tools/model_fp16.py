# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy>=1.26",
#   "safetensors>=0.4",
#   "torch>=2.3",
# ]
# ///
"""fp16 copies of the search models for the data release (P8.34, decision 0148).

The data release ships the bge-m3 embedder and the bge-reranker-v2-m3 reranker in the Hugging
Face hub-cache layout (`models/hub/models--<org>--<name>/snapshots/<rev>/…`; the PC points
`HF_HUB_CACHE` there). Upstream both weight files are float32 (2.27 GB each). This tool writes a
second hub cache, `build/models/fp16/hub`, with the same revisions and the same config and
tokenizer files, and the weights as one float16 `model.safetensors` (half the bytes). `publish.py`
ships the models from that cache.

    uv run tools/model_fp16.py convert [--out build/models/fp16/hub]   # write, then check the pins
    uv run tools/model_fp16.py verify  [--hub build/models/fp16/hub]   # sha256 of every pinned file

Loading is unchanged: `semsearch.Embedder` and `Reranker` call `from_pretrained(repo,
revision=rev)` and then cast the model themselves (`.half()` on MPS or CUDA, `.float()` on the
CPU), so the CPU still computes in float32; only the stored weights are rounded to float16. With
the fp16 file in the snapshot, transformers reads `model.safetensors` (it prefers safetensors over
`pytorch_model.bin`), so every released app (transformers 5.24.1 and that cast since P8.5a) loads it.
The Mac keeps its own hub cache (`~/.cache/huggingface/hub`) untouched: its indexing runs on the
upstream float32 files.

Only floating-point tensors are cast; integer buffers (position ids) keep their dtype; tensor
names are the upstream ones. The output is deterministic (safetensors sorts the tensors), so the
sha256 pins below hold for every rerun.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEIGHT_NAMES = ("model.safetensors", "pytorch_model.bin")      # upstream weight files, preferred first
SKIP = {"README.md", ".gitattributes"}
OUT_FILE = "model.safetensors"

# (repo, revision) -> the fp16 weight file written by `convert` from the upstream file
PINS: dict[tuple[str, str], dict] = {
    ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181"): {
        "source": "pytorch_model.bin",
        "source_sha256": "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38",
        "size": 1_135_554_344,
        "sha256": "68440cc1b73b9af8ab85ecdc138b51877493ffbcec92a0a16e5d7e518eb22908",
    },
    ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"): {
        "source": "model.safetensors",
        "source_sha256": "d9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286",
        "size": 1_135_559_698,
        "sha256": "6eecfd9ef7453db420f3e0c9781a8297e4e4204d3783cff3b07915b435e749d8",
    },
}


def repo_dir(repo: str) -> str:
    return f"models--{repo.replace('/', '--')}"


def snapshot(hub: Path, repo: str, rev: str) -> Path:
    return hub / repo_dir(repo) / "snapshots" / rev


def default_out() -> Path:
    """build/models/fp16/hub of the checkout holding build/ (a worktree links it)."""
    v = os.environ.get("BIBLICA_FP16_HUB")
    return Path(v) if v else ROOT / "build" / "models" / "fp16" / "hub"


def upstream_hub() -> Path:
    v = os.environ.get("HF_HUB_CACHE")
    if v:
        return Path(v)
    return Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"


def model_revs() -> list[tuple[str, str]]:
    """(repo, revision) of the embedder and reranker, read from tools/semsearch.py (no import)."""
    import re
    src = (ROOT / "tools" / "semsearch.py").read_text(encoding="utf-8")
    g = lambda k: re.search(rf'^{k} = "([^"]+)"', src, re.M).group(1)  # noqa: E731
    return [(g("MODEL"), g("MODEL_REV")), (g("RERANK_MODEL"), g("RERANK_REV"))]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(8 << 20):
            h.update(b)
    return h.hexdigest()


def check(hub: Path, repo: str, rev: str, pin: dict | None = None) -> str | None:
    """None when the fp16 snapshot of (repo, rev) under `hub` holds the pinned weight file and no
    upstream weight file; else what is wrong."""
    pin = pin if pin is not None else PINS.get((repo, rev))
    if not pin or not pin.get("sha256"):
        return f"{repo}@{rev[:8]}: no fp16 pin in tools/model_fp16.py"
    snap = snapshot(hub, repo, rev)
    f = snap / OUT_FILE
    if not f.is_file():
        return f"{repo}@{rev[:8]}: {f} missing (run: uv run tools/model_fp16.py convert)"
    if f.stat().st_size != pin["size"]:
        return f"{repo}@{rev[:8]}: {f} is {f.stat().st_size} bytes, pinned {pin['size']}"
    if sha256(f) != pin["sha256"]:
        return f"{repo}@{rev[:8]}: {f} sha256 differs from the pin"
    if (snap / "pytorch_model.bin").exists():
        return f"{repo}@{rev[:8]}: {snap} still holds pytorch_model.bin"
    return None


def convert_one(src_snap: Path, dst_snap: Path, pin: dict | None) -> dict:
    import torch
    from safetensors.torch import load_file, save_file
    src = next((src_snap / n for n in WEIGHT_NAMES if (src_snap / n).is_file()), None)
    if src is None:
        raise SystemExit(f"no weight file in {src_snap}")
    if pin and pin.get("source_sha256") and src.name == pin["source"]:
        got = sha256(src)
        if got != pin["source_sha256"]:
            raise SystemExit(f"{src}: sha256 {got} is not the pinned upstream file")
    if src.suffix == ".safetensors":
        sd = load_file(str(src))
    else:
        sd = torch.load(str(src), map_location="cpu", weights_only=True)
    out, n16 = {}, 0
    for k, t in sd.items():
        if t.is_floating_point():
            t = t.to(torch.float16)
            n16 += 1
        out[k] = t.contiguous().clone()            # own storage: save_file refuses shared tensors
    if dst_snap.exists():
        shutil.rmtree(dst_snap)
    dst_snap.mkdir(parents=True)
    for f in sorted(src_snap.rglob("*")):
        rel = f.relative_to(src_snap)
        if not f.is_file() or f.name in SKIP or f.name in WEIGHT_NAMES:
            continue
        (dst_snap / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f.resolve(), dst_snap / rel)
    tmp = dst_snap / (OUT_FILE + ".tmp")
    save_file(out, str(tmp), metadata={"format": "pt"})
    tmp.rename(dst_snap / OUT_FILE)
    w = dst_snap / OUT_FILE
    return {"source": src.name, "source_size": src.stat().st_size, "tensors": len(out),
            "fp16_tensors": n16, "size": w.stat().st_size, "sha256": sha256(w)}


def cmd_convert(a) -> int:
    src_hub, out = Path(a.src_hub), Path(a.out)
    rep, bad = {}, []
    for repo, rev in model_revs():
        pin = PINS.get((repo, rev))
        r = convert_one(snapshot(src_hub, repo, rev), snapshot(out, repo, rev), pin)
        rep[f"{repo}@{rev}"] = r
        if pin and pin.get("sha256") and (r["sha256"], r["size"]) != (pin["sha256"], pin["size"]):
            bad.append(f"{repo}: wrote {r['sha256']} ({r['size']} bytes), pinned {pin['sha256']} ({pin['size']})")
    print(json.dumps(rep, indent=1))
    for b in bad:
        print(f"PIN MISMATCH {b}", file=sys.stderr)
    return 1 if bad else 0


def cmd_verify(a) -> int:
    errs = [e for repo, rev in model_revs() if (e := check(Path(a.hub), repo, rev))]
    for e in errs:
        print(e, file=sys.stderr)
    print("ok" if not errs else f"{len(errs)} problem(s)")
    return 1 if errs else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("convert")
    s.add_argument("--src-hub", default=str(upstream_hub()))
    s.add_argument("--out", default=str(default_out()))
    s.set_defaults(fn=cmd_convert)
    s = sub.add_parser("verify")
    s.add_argument("--hub", default=str(default_out()))
    s.set_defaults(fn=cmd_verify)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
