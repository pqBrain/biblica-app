# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "numpy>=1.26", "safetensors>=0.4"]
# ///
"""Tests for tools/model_fp16.py and the fp16 model source of tools/publish.py (P8.34).
torch and transformers come from the mac lane's extra packages; the tests skip without them.
Run: uv run --with pytest --with torch --with transformers --with safetensors pytest tools/test_model_fp16.py"""

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_fp16 as MF  # noqa: E402
import publish as P  # noqa: E402

REPO, REV = "org/tiny", "0123456789abcdef0123456789abcdef01234567"


def tiny_snapshot(hub: Path, kind: str = "safetensors") -> Path:
    """A 1-layer XLM-RoBERTa in the hub layout, fp32 weights as model.safetensors or a .bin."""
    torch = pytest.importorskip("torch")
    tr = pytest.importorskip("transformers")
    cfg = tr.XLMRobertaConfig(vocab_size=64, hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
                              intermediate_size=32, max_position_embeddings=40)
    torch.manual_seed(0)
    m = tr.XLMRobertaModel(cfg).float().eval()
    snap = MF.snapshot(hub, REPO, REV)
    snap.mkdir(parents=True)
    cfg.save_pretrained(snap)
    sd = {k: v.contiguous().clone() for k, v in m.state_dict().items()}
    if kind == "bin":
        torch.save(sd, snap / "pytorch_model.bin")
    else:
        from safetensors.torch import save_file
        save_file(sd, str(snap / "model.safetensors"), metadata={"format": "pt"})
    (snap / "README.md").write_text("upstream readme")
    (snap / "1_Pooling").mkdir()
    (snap / "1_Pooling" / "config.json").write_text("{}")
    return snap


@pytest.mark.parametrize("kind", ["safetensors", "bin"])
def test_convert_writes_fp16_and_loads_with_the_runtime_cast(tmp_path, kind):
    torch = pytest.importorskip("torch")
    tr = pytest.importorskip("transformers")
    from safetensors.torch import load_file
    src = tiny_snapshot(tmp_path / "up", kind)
    dst = MF.snapshot(tmp_path / "f16", REPO, REV)
    r = MF.convert_one(src, dst, None)
    assert r["fp16_tensors"] == r["tensors"] > 0
    assert sorted(p.name for p in dst.iterdir()) == ["1_Pooling", "config.json", "model.safetensors"]
    assert (dst / "1_Pooling" / "config.json").read_text() == "{}"
    sd16 = load_file(str(dst / "model.safetensors"))
    assert {t.dtype for t in sd16.values()} == {torch.float16}
    # deterministic: a second conversion gives the same bytes
    again = MF.convert_one(src, MF.snapshot(tmp_path / "f16b", REPO, REV), None)
    assert again["sha256"] == r["sha256"] == hashlib.sha256((dst / "model.safetensors").read_bytes()).hexdigest()
    # the loader of semsearch: from_pretrained(repo, revision) from the hub cache, then its own cast
    kw = {"revision": REV, "local_files_only": True}
    m32 = tr.AutoModel.from_pretrained(REPO, cache_dir=tmp_path / "up", **kw).float().eval()
    m16 = tr.AutoModel.from_pretrained(REPO, cache_dir=tmp_path / "f16", **kw).float().eval()
    assert {p.dtype for p in m16.parameters()} == {torch.float32}          # CPU runtime stays fp32
    ids = torch.tensor([[0, 5, 9, 17, 2]])
    with torch.inference_mode():
        a = m32(input_ids=ids).last_hidden_state[:, 0]
        b = m16(input_ids=ids).last_hidden_state[:, 0]
    assert torch.nn.functional.cosine_similarity(a, b).item() > 0.999
    assert {p.dtype for p in m16.half().parameters()} == {torch.float16}    # the MPS cast


def test_check_against_the_pin(tmp_path):
    pytest.importorskip("torch")
    src = tiny_snapshot(tmp_path / "up")
    r = MF.convert_one(src, MF.snapshot(tmp_path / "f16", REPO, REV), None)
    pin = {"size": r["size"], "sha256": r["sha256"]}
    assert MF.check(tmp_path / "f16", REPO, REV, pin) is None
    assert "sha256" in MF.check(tmp_path / "f16", REPO, REV, pin | {"sha256": "0" * 64})
    assert "bytes" in MF.check(tmp_path / "f16", REPO, REV, pin | {"size": 1})
    assert "missing" in MF.check(tmp_path / "nohub", REPO, REV, pin)
    assert "no fp16 pin" in MF.check(tmp_path / "f16", REPO, REV, {})


def test_pins_cover_the_pinned_revisions():
    """Every (repo, revision) semsearch loads has a full fp16 pin, half the upstream size."""
    revs = MF.model_revs()
    assert len(revs) == 2
    for key in revs:
        pin = MF.PINS[key]
        assert len(pin["sha256"]) == 64 and len(pin["source_sha256"]) == 64
        assert 1.0e9 < pin["size"] < 1.2e9


def fake_hub(hub: Path, repo: str, rev: str, weights: dict[str, bytes]) -> Path:
    snap = MF.snapshot(hub, repo, rev)
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "tokenizer.json").write_text("{}")
    for n, b in weights.items():
        (snap / n).write_bytes(b)
    return snap


def test_publish_ships_the_pinned_fp16_weights(tmp_path, monkeypatch):
    revs = P.model_revs()
    pins = {}
    for repo, rev in revs:
        fake_hub(tmp_path / "hub", repo, rev, {"pytorch_model.bin": b"f" * 64})
        w = repo.encode() * 3
        fake_hub(tmp_path / "f16", repo, rev, {"model.safetensors": w})
        pins[(repo, rev)] = {"size": len(w), "sha256": hashlib.sha256(w).hexdigest()}
    monkeypatch.setattr(MF, "PINS", pins)
    root = tmp_path / "root"
    root.mkdir()
    items, notes = P.default_items(root, hub=tmp_path / "hub", f16=tmp_path / "f16")
    models = sorted(i.target for i in items if i.target.startswith("models/"))
    assert not [n for n in notes if "model" in n]
    assert all("/snapshots/" in t for t in models)
    assert sum(t.endswith("/model.safetensors") for t in models) == 2
    assert not [t for t in models if t.endswith("pytorch_model.bin")]
    assert all(str(i.source).startswith(str((tmp_path / "f16").resolve())) for i in items
               if i.target.startswith("models/"))
    # an explicit hub without f16 ships that hub as before (tests, custom sources)
    items, _ = P.default_items(root, hub=tmp_path / "hub")
    assert sum(i.target.endswith("pytorch_model.bin") for i in items) == 2
    # a wrong fp16 file stops the publish
    repo, rev = revs[0]
    (MF.snapshot(tmp_path / "f16", repo, rev) / "model.safetensors").write_bytes(b"x" * pins[(repo, rev)]["size"])
    with pytest.raises(SystemExit, match="fp16 weights not ready"):
        P.default_items(root, hub=tmp_path / "hub", f16=tmp_path / "f16")


def test_publish_missing_fp16_copy_stops_but_no_model_is_a_note(tmp_path, monkeypatch):
    revs = P.model_revs()
    monkeypatch.setattr(MF, "PINS", {k: {"size": 1, "sha256": "0" * 64} for k in revs})
    root = tmp_path / "root"
    root.mkdir()
    # no model anywhere: noted, as before P8.34
    items, notes = P.default_items(root, hub=tmp_path / "hub", f16=tmp_path / "f16")
    assert sum("missing model" in n for n in notes) == 2
    # the upstream model is here but its fp16 copy is not: stop, say how to make it
    for repo, rev in revs:
        fake_hub(tmp_path / "hub", repo, rev, {"pytorch_model.bin": b"f"})
    with pytest.raises(SystemExit, match="model_fp16.py convert"):
        P.default_items(root, hub=tmp_path / "hub", f16=tmp_path / "f16")
