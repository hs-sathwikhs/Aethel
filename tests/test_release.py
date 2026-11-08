"""Release policy, immutable packaging and inference from a clean model load."""

import json

import pytest

pytest.importorskip("mlflow")
pytest.importorskip("peft")

import mlflow
from fastapi.testclient import TestClient

from aethel import release
from aethel.commands.commit import run_commit
from aethel.commands.train import run_training
from aethel.core.errors import AethelError
from aethel.serving import app
from tests.test_training_pipeline import training_repo as training_repo


@pytest.mark.parametrize(("accuracy", "f1", "spec", "accepted"), [
    (0.8, 0.8, "one", True), (0.7999, 0.9, "one", False), (0.9, 0.7999, "one", False),
    (0.895, 0.895, "same", True), (0.89499, 0.9, "same", False),
    (0.9, 0.89499, "same", False), (0.9, 0.9, "different", False),
    (float("nan"), 0.9, "one", False), (1.1, 0.9, "one", False),
])
def test_gate(accuracy, f1, spec, accepted):
    champ = None if spec == "one" else {"accuracy": 0.9, "macro_f1": 0.9, "validation_spec": "same"}
    candidate = {"accuracy": accuracy, "macro_f1": f1, "validation_spec": spec}
    if accepted:
        release.check_gate(candidate, champ)
    else:
        with pytest.raises(AethelError):
            release.check_gate(candidate, champ)


def test_snapshot_to_prediction(training_repo, monkeypatch, tmp_path):
    import torch

    from aethel.evaluation.inference import load_model_for_evaluation

    repo, config = training_repo
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/mlflow.db")
    # This miniature random model exercises packaging. The SST-2 floors are tested separately.
    monkeypatch.setattr(release, "FLOOR", 0)
    snapshot = tmp_path / "cache-snapshot"
    snapshot.mkdir()
    for source in (tmp_path / "tiny-model").iterdir():
        (snapshot / source.name).symlink_to(source)
    monkeypatch.setattr(release, "snapshot_download", lambda *args, **kw: str(snapshot))
    info = run_training(str(config))
    run_commit(message="fixture", require_evaluation=True)
    digest = repo.refs.read_branch("main")
    client = mlflow.MlflowClient()
    assert client.get_run(info["mlflow_run_id"]).data.tags["aethel.commit"] == digest
    model = release.promote(digest, "tiny")
    assert release.promote(digest, "tiny").version == model.version
    assert release.current_champion(client, "tiny") is None
    expected, tokenizer = load_model_for_evaluation(repo.workspace_dir)
    texts = ["good movie", "bad movie"]
    with torch.inference_mode():
        scores, labels = expected(**tokenizer(texts, padding=True, return_tensors="pt")).logits.softmax(-1).max(-1)
    # Move the source base away so prediction must load the packaged copy.
    (tmp_path / "tiny-model").rename(tmp_path / "original-model")
    monkeypatch.setenv("MODEL_VERSION", str(model.version))
    monkeypatch.setenv("MODEL_NAME", "tiny")
    with TestClient(app) as api:
        body = api.post("/v1/predict", json={"texts": texts}).json()
        assert body["commit"] == digest and body["version"] == str(model.version)
        assert [p["score"] for p in body["predictions"]] == pytest.approx(scores.tolist(), abs=1e-6)
        assert [p["label"] for p in body["predictions"]] == [info["label_names"][i] for i in labels]
        assert api.get("/readyz").json()["commit"] == digest
        assert api.get("/healthz").status_code == 200
        assert api.post("/v1/predict", json={"texts": [" "]}).status_code == 422
        assert 'aethel_requests_total{status="200"}' in api.get("/metrics").text
    assert json.loads((repo.workspace_dir / "training_info.json").read_text())["mlflow_run_id"] == model.run_id
