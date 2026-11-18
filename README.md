# Aethel

**Version control and provenance for LoRA adapters.**

Aethel records adapter snapshots, training settings, and evaluation results against a pinned
base-model revision. Use the CLI to branch experiments, compare effective LoRA weight updates,
and share hash-verified history through a self-hosted Hub.

The optional release workflow links a measured snapshot to MLflow, packages the adapter with
its exact base and tokenizer, and serves a numbered model version through FastAPI.

## Quick start

Use Python 3.10 or newer. From the checkout root, create a virtual environment and install the
CLI and Hub.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[hub]'
```

Seed a sample repository and start the Hub locally.

```bash
python scripts/seed_demo.py --dir .demo/quickstart
AETHEL_HUB_HOST=127.0.0.1 AETHEL_HUB_DATA=.demo/quickstart/hub-data python -m hub
```

Open `http://127.0.0.1:8000` to browse the sample history. The sample uses synthetic adapter
bytes and metrics. In a second terminal, activate the same environment from the checkout root,
then clone the sample and verify its local objects.

```bash
aethel clone sentiment-lora .demo/sentiment-copy --remote http://127.0.0.1:8000
cd .demo/sentiment-copy
aethel log
aethel fsck
```

Use a fresh demo directory and clone destination when repeating the quick start.

## Install options

| Install | Use |
| --- | --- |
| `python -m pip install -e .` | CLI for local history and Hub transfers |
| `python -m pip install -e '.[hub]'` | Hub server and dashboard |
| `python -m pip install -e '.[ml]'` | Training, held-out evaluation, and adapter comparison |
| `python -m pip install -e '.[ml,hub,release]'` | MLflow tracking, packaging and CPU inference |
| `python -m pip install -e '.[provenance]'` | EVM checkpoint publishing and verification |

## Architecture

```mermaid
flowchart LR
    Train[Train and validate] --> Snapshot[Aethel snapshot]
    Train --> Run[MLflow run]
    Snapshot --> Hub[Artifact Hub]
    Snapshot --> Gate[Release gate]
    Run --> Gate
    Gate --> Registry[Numbered pyfunc model]
    Registry --> Service[FastAPI on Kubernetes]
```

- The CLI stores SHA-256-addressed blobs, trees, and commits in `.aethel/`. Each commit records its base revision and at most one parent. [CLI and storage](aethel/)
- The Hub validates published histories, advances branch tips by fast-forward, and appends accepted commits to a Merkle log. Its dashboard displays history, metrics, and proofs. [Hub](hub/)
- A separate worker mirrors adapter blobs to IPFS and publishes log checkpoints. Independent verifiers check commit inclusion against a trusted chain, contract, and log ID. [Checkpoint contract](contracts/AethelCheckpoint.sol)

## Documentation

- Train an adapter from a CSV dataset, evaluate it, and publish it to a Hub. [User guide](docs/guide.md)
- Deploy a Hub, verify checkpoints, and recover deployment data. [Hub operations](docs/operations.md)
- Train the SST-2 pilot, promote a version, measure a rollout and roll back. [Model releases](docs/operations.md#model-releases)

## SST-2 pilot

Two DistilBERT LoRA adapters used the same 5,000 distinct labeled examples from the SST-2
training corpus, with 3,002 for training, 999 for validation and 999 reserved for final testing.
The base revision, dataset fingerprint and split membership are recorded with each snapshot.

| Training seed | Validation accuracy | Validation macro-F1 |
| --- | ---: | ---: |
| 42 | 86.79% | 0.8658 |
| 43 | 87.59% | 0.8746 |

The training-majority classifier scored 55.16% accuracy and 0.3555 macro-F1 on validation.
Seed 43 was selected on validation. On the reserved test subset it scored **86.49% accuracy
and 0.8638 macro-F1**. The test split was scored once, after selection. Reproduce the training
with `python scripts/prepare_review_models.py --dir .demo/release --samples 5000 --epochs 2`.

One request to `POST /v1/predict` on local registry version 2 returned snapshot
`3f5e1bb7874bb0396c43273a827adc2d0099dd405ce1db16e09418c71951eb0c` and these predictions:

| Input | Label | Score |
| --- | --- | ---: |
| A thoughtful film with terrific performances. | positive | 0.9997 |
| The plot was tedious and the acting was dreadful. | negative | 0.9920 |

## Development

```bash
python -m pip install -e '.[dev,hub]'
python -m pytest tests/
ruff check .
```

See the dependency sets for training tests, coverage, and contract artifact builds in the
[CI workflow](.github/workflows/ci.yml).
