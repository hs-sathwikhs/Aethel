# Aethel

**Version control and provenance for LoRA adapters.**

Aethel records adapter snapshots, training settings, and evaluation results against a pinned
base-model revision. Use the CLI to branch experiments, compare effective LoRA weight updates,
and share hash-verified history through a self-hosted Hub.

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
| `python -m pip install -e '.[provenance]'` | EVM checkpoint publishing and verification |

## Architecture

- The CLI stores SHA-256-addressed blobs, trees, and commits in `.aethel/`. Each commit records its base revision and at most one parent. [CLI and storage](aethel/)
- The Hub validates published histories, advances branch tips by fast-forward, and appends accepted commits to a Merkle log. Its dashboard displays history, metrics, and proofs. [Hub](hub/)
- A separate worker mirrors adapter blobs to IPFS and publishes log checkpoints. Independent verifiers check commit inclusion against a trusted chain, contract, and log ID. [Checkpoint contract](contracts/AethelCheckpoint.sol)

## Documentation

- Train an adapter from a CSV dataset, evaluate it, and publish it to a Hub. [User guide](docs/guide.md)
- Deploy a Hub, verify checkpoints, and recover deployment data. [Hub operations](docs/operations.md)

## Development

```bash
python -m pip install -e '.[dev,hub]'
python -m pytest tests/
ruff check .
```

See the dependency sets for training tests, coverage, and contract artifact builds in the
[CI workflow](.github/workflows/ci.yml).
