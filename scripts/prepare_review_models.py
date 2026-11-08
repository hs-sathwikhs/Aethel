"""Prepare two small measured DistilBERT adapters for the publication demo.

Downloads public SST-2 rows and a pinned base. Never invents metrics or replaces
an existing demo directory. Public pinning and checkpoint transactions are separate.
"""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BASE_REVISION = "12040accade4e8a0f71eabdb258fecc2e7e948be"


def pilot_rows(count):
    import pyarrow.parquet as pq
    from huggingface_hub import hf_hub_download

    from scripts.setup_demo_data import exclude_ambiguous_rows

    source = hf_hub_download("glue", "sst2/train-00000-of-00001.parquet", repo_type="dataset",
                             revision="bcdcba79d07bc864c1c254ccfcedcce55bcc9a8c")
    data = pq.read_table(source, columns=["sentence", "label"]).to_pylist()
    rows, _ = exclude_ambiguous_rows([{"text": row["sentence"], "label": row["label"]} for row in data])
    unique = {}
    for row in rows:
        unique.setdefault(" ".join(row["text"].split()).casefold(), row)
        if len(unique) == count:
            break
    return unique.values()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / ".demo" / "public-review")
    parser.add_argument("--samples", type=int, default=600)
    parser.add_argument("--epochs", type=int, default=1)
    args = parser.parse_args()
    if not 100 <= args.samples <= 5000:
        raise SystemExit("Choose between 100 and 5000 pilot examples")
    if args.epochs < 1:
        raise SystemExit("Choose at least one epoch")
    target = args.dir.resolve()
    target.mkdir(parents=True, exist_ok=True)
    work = target / "work"
    try:
        work.mkdir()
    except FileExistsError as exc:
        raise SystemExit("Review work path already exists; choose a new --dir") from exc

    import torch

    from aethel.commands.commit import run_commit
    from aethel.commands.init import default_author
    from aethel.commands.train import run_training
    from aethel.core.repo import Repo
    from aethel.remote.objects import UPLOAD_ORDER, build_push_plan
    from hub.log import TransparencyLog
    from hub.storage import HubStorage

    torch.set_num_threads(min(4, torch.get_num_threads()))
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    model_id = "distilbert/distilbert-base-uncased"
    revision = BASE_REVISION
    rows = pilot_rows(args.samples)
    with (work / "reviews.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["text", "label"])
        writer.writerows((row["text"], row["label"]) for row in rows)
    print(f"Downloaded {len(rows)} public SST-2 examples; pinned base revision {revision}", flush=True)
    repo = Repo.create(work, {"model_id": model_id, "revision_sha": revision, "author": default_author()})
    records = []
    os.chdir(work)
    for seed in (42, 43):
        config = work / f"seed-{seed}.yaml"
        config.write_text(
            "dataset: reviews.csv\ntask_type: sequence_classification\n"
            "label_names: [negative, positive]\nlora_rank: 4\nlora_alpha: 8\n"
            f"batch_size: 8\nepochs: {args.epochs}\nlearning_rate: 0.0003\n"
            f"seed: {seed}\nsplit_seed: 42\nmax_length: 64\neval_batch_size: 16\n"
        )
        run_training(str(config))
        run_commit(message=f"SST-2 pilot, training seed {seed}", require_evaluation=True)
        digest = repo.refs.read_branch("main")
        info = repo.objects.read_json("commits", digest)["training_info"]
        records.append({"commit": digest, "seed": seed, "evaluation": info["evaluation"]})
        print(f"Committed seed {seed}: {digest}", flush=True)
    storage = HubStorage(target / "hub-data")
    plan = build_push_plan(repo, "main", records[-1]["commit"])
    for kind in UPLOAD_ORDER:
        for digest in plan.commit_order if kind == "commits" else sorted(plan.objects.get(kind, set())):
            content = repo.objects.path_for(kind, digest).read_bytes()
            if kind == "blobs":
                storage.put_blob(digest, content)
            else:
                storage.put_json_object(kind, digest, content)
    storage.publish_branch("distilbert-sst2-review", "main", records[-1]["commit"], log=TransparencyLog(target / "hub-data" / "log.jsonl"))
    report = {"scope": "small real-data pilot; validation results only", "dataset": "glue/sst2", "downloaded_rows": len(rows), "model_id": model_id, "revision": revision, "runs": records}
    (target / "models.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Prepared two measured adapters and Hub store at {target}", flush=True)


if __name__ == "__main__":
    main()
