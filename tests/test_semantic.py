"""Genuine local inference with the embedding model. Skipped when the model files are not installed."""

import json

import numpy as np
import pytest

from industrial_ops import embeddings
from industrial_ops.pipeline import Pipeline
from industrial_ops.retrieval import EXAMPLES_FILE, Retriever, load_examples

pytestmark = pytest.mark.skipif(not embeddings.installed(), reason="embedding model not installed")


@pytest.fixture(scope="module")
def pipeline():
    return Pipeline(embedder=embeddings.Embedder())


def test_vectors_have_unit_length_and_reflect_meaning(pipeline):
    e = pipeline.retriever.embedder
    a, b, c = (e.embed(t) for t in ("The pump is leaking", "Fluid drips from the pump", "The canteen serves soup"))
    assert abs(float(a @ a) - 1) < 1e-5 and float(a @ b) > float(a @ c) + 0.1


def test_paraphrase_without_any_hazard_keyword_reaches_safety_review(pipeline):
    text = "A colleague got his sleeve pulled into the rollers"
    assert Pipeline(restrict=False).assess(text, "CONV-401").decision.route != "safety_review"
    assert pipeline.assess(text, "CONV-401").decision.route == "safety_review"


def test_live_terminals_regression(pipeline):
    """Missed in the holdout 3 score, fixed afterwards in engine 2.1.1."""
    text = "Blanking plate is missing in the distribution board, a finger fits in next to the live terminals."
    assert pipeline.assess(text, "PANEL-951").decision.route == "safety_review"


def test_mode_and_result_are_stable(pipeline):
    first, second = (pipeline.assess("Remote rack loses its connection twice per shift", "PLC-501").public() for _ in range(2))
    first.pop("elapsed_ms"), second.pop("elapsed_ms")
    assert first == second and first["mode"] == "embeddings"


def test_damaged_model_file_is_refused(tmp_path):
    for name in embeddings.FILES:
        (tmp_path / name).write_bytes(b"x")
    assert not embeddings.installed(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        embeddings.Embedder(tmp_path)


def test_known_old_reports_bring_the_interlock_passage_forward(pipeline):
    """Missed by engine 3.1.0 on set 5. The words of the report do not occur in the passage."""
    text = "The hood can be lifted while the cutter spins."
    hits = pipeline.retriever.search(text, "line", "safety")
    assert "M-SAFETY-01" in [h.chunk.chunk_id for h in hits]
    without = Retriever(pipeline.corpus, pipeline.retriever.embedder, examples=(np.zeros((0, 384), np.float32), []))
    assert "M-SAFETY-01" not in [h.chunk.chunk_id for h in without.search(text, "line", "safety")]


def test_examples_do_not_lift_the_equipment_filter(pipeline):
    found = {h.chunk.chunk_id for h in pipeline.retriever.search("Oil in the hydraulic tank is milky", "conveyor", "maintenance", k=99)}
    assert "M-PRESS-02" not in found


def test_examples_of_another_model_or_length_are_refused(tmp_path):
    data = json.loads(EXAMPLES_FILE.read_text(encoding="utf-8"))
    file = tmp_path / "examples.json"
    for change in ({"embedding_sha256": "0" * 64}, {"references": data["references"][1:]}):
        file.write_text(json.dumps(data | change), encoding="utf-8")
        with pytest.raises(ValueError):
            load_examples(file)
