"""Optional MLflow tracking for measured training runs."""

from mlflow import MlflowClient, set_experiment
from mlflow.entities import Metric, Param


def track(info: dict) -> str:
    from time import time

    client = MlflowClient()
    experiment = set_experiment("Aethel")
    measured = info["evaluation"].get("current") or {}
    tags = {"adapter_sha256": measured.get("adapter_sha256", ""),
            "validation_spec": measured.get("evaluation_spec", {}).get("hash", "")}
    run_id = client.create_run(experiment.experiment_id, tags=tags).info.run_id
    keys = ("model_id", "revision_sha", "seed", "split_seed", "lora_rank", "lora_alpha",
            "epochs", "learning_rate", "batch_size", "max_length")
    metrics = {**info.get("metrics", {}), **measured}
    timestamp = int(time() * 1000)
    try:
        client.log_batch(run_id, params=[Param(k, str(info[k])) for k in keys],
                         metrics=[Metric(k, v, timestamp, 0) for k, v in metrics.items()
                                  if isinstance(v, (float, int))])
    except Exception:
        client.set_terminated(run_id, status="FAILED")
        raise
    client.set_terminated(run_id)
    return run_id
