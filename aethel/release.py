"""Register immutable, validated Aethel snapshots in MLflow."""

import re
import shutil
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import mlflow
from huggingface_hub import snapshot_download
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException
from mlflow.models import ModelSignature
from mlflow.types import ColSpec, Schema

from aethel.core.atomic import atomic_copy_file, file_lock
from aethel.core.commits import resolve_commitish
from aethel.core.errors import AethelError
from aethel.core.repo import Repo
from aethel.evaluation.protocol import evaluation_spec, load_split
from aethel.tracking import track

FLOOR = 0.80
TOLERANCE = 0.005
METRICS = ("accuracy", "macro_f1")


def check_gate(candidate, champion=None):
    if not candidate.get("validation_spec"):
        raise AethelError("Missing validation specification")
    if champion and candidate["validation_spec"] != champion.get("validation_spec"):
        raise AethelError("Champion and candidate have different validation specifications")
    for metric in METRICS:
        try:
            score = float(candidate[metric])
            previous = float(champion[metric]) if champion else FLOOR
        except (KeyError, TypeError, ValueError) as exc:
            raise AethelError(f"Missing or invalid {metric}") from exc
        if not (0 <= score <= 1 and 0 <= previous <= 1):
            raise AethelError(f"Invalid {metric} for release")
        if score < FLOOR or score + 1e-12 < previous - TOLERANCE:
            raise AethelError(f"Gate rejected {metric}={score:.6f} (floor {FLOOR}, champion {previous:.6f})")


def current_champion(client, name):
    try:
        current = client.get_registered_model(name).aliases.get("champion")
    except MlflowException as exc:
        if exc.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
        return None
    return client.get_model_version(name, current) if current else None


def promote(target: str, name: str):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise AethelError("Use letters, digits, dots, underscores or hyphens for the registry name")
    repo = Repo.discover()
    _, digest = resolve_commitish(repo, target)
    commit = repo.objects.read_json("commits", digest)
    info = commit["training_info"]
    result = info.get("evaluation", {})
    measured = result.get("current") or {}
    if result.get("status") != "measured" or info.get("stub") or not info.get("label_names"):
        raise AethelError("Promotion requires measured validation and explicit label names")
    spec = evaluation_spec(info)
    files = repo.objects.read_tree(commit["tree"])
    base_ref = repo.objects.read_json("bases", commit["base"])
    if (base_ref["model_id"] != info["model_id"] or base_ref["revision_sha"] != spec["revision_sha"]
            or measured.get("evaluation_spec") != spec or measured.get("adapter_sha256") != commit["adapter_blob"]
            or files.get("adapter_model.safetensors") != commit["adapter_blob"]
            or measured.get("adapter_config_sha256") != files.get("adapter_config.json")
            or measured.get("training_info_sha256") != files.get("training_info.json")):
        raise AethelError("Validation evidence does not match the stored snapshot")
    tags = {"aethel.commit": digest, "validation_spec": spec["hash"],
            **{k: str(measured[k]) for k in METRICS}}
    client = MlflowClient()
    with file_lock(repo.aethel_dir / "promote.lock"):
        champion = current_champion(client, name)
        check_gate(tags, champion.tags if champion else None)
        matches = client.search_model_versions(f"name = '{name}' AND tags.`aethel.commit` = '{digest}'")
        if matches:
            return client.get_model_version(name, matches[0].version)
        run_id = info.get("mlflow_run_id")
        if run_id:
            try:
                client.get_run(run_id)
            except MlflowException as exc:
                if exc.error_code != "RESOURCE_DOES_NOT_EXIST":
                    raise
                run_id = None
        run_id = run_id or track(info)
        client.set_tag(run_id, "aethel.commit", digest)
        artifact = f"releases/{digest}"
        with TemporaryDirectory(dir=repo.aethel_dir) as tmp:
            adapter = Path(tmp) / "adapter"
            for filename in ("adapter_model.safetensors", "adapter_config.json", "training_info.json"):
                blob = files[filename]
                atomic_copy_file(repo.objects.blob_path(blob), adapter / filename, expected_hash=blob)
            patterns = ["*.json", "*.safetensors", "*.txt", "*.model", "*.tiktoken"]
            snapshot = Path(snapshot_download(info["model_id"], revision=info["revision_sha"], allow_patterns=patterns))
            base = Path(tmp) / "base"
            base.mkdir()
            # Hub snapshots link to a shared blob cache. Bundle regular files for a portable package.
            for pattern in patterns:
                for path in snapshot.glob(pattern):
                    shutil.copyfile(path, base / path.name)
            training = load_split(repo.root, info["data_manifest"], "train")
            long_rate = sum(len(row["text"]) >= 128 for row in training) / len(training)
            majority = Counter(row["label"] for row in training).most_common(1)[0][0]
            p = measured["class_support"][majority] / measured["sample_count"]
            client.log_metric(run_id, "majority_validation_accuracy", p)
            client.log_metric(run_id, "majority_validation_macro_f1", 2 * p / ((1 + p) * len(info["label_names"])))
            package = Path(tmp) / "model"
            mlflow.pyfunc.save_model(
                path=str(package), python_model=str(Path(__file__).with_name("pyfunc_model.py")),
                artifacts={"base": str(base), "adapter": str(adapter)},
                code_paths=[str(Path(__file__).parent / "evaluation" / "inference.py")],
                metadata={"aethel_commit": digest, "training_long_text_rate": long_rate},
                signature=ModelSignature(Schema([ColSpec("string", "text")]),
                                         Schema([ColSpec("string", "label"), ColSpec("double", "score")])),
                pip_requirements=["--extra-index-url https://download.pytorch.org/whl/cpu"] +
                                 [f"{p}=={version(p)}" for p in
                                  ("mlflow", "torch", "transformers", "peft", "pandas", "safetensors")],
            )
            client.log_artifacts(run_id, str(package), artifact)
        try:
            client.create_registered_model(name)
        except MlflowException as exc:
            if exc.error_code != "RESOURCE_ALREADY_EXISTS":
                raise
        return client.create_model_version(name, f"runs:/{run_id}/{artifact}", run_id=run_id, tags=tags)
