# Hub operations

## Run a Hub

Use the virtual environment from the checkout root.

```bash
python -m pip install -e '.[hub]'
AETHEL_HUB_HOST=127.0.0.1 python -m hub
```

Open `http://127.0.0.1:8000`. The Hub stores data in `./hub-data` by default. For deployments,
set `AETHEL_HUB_DATA` to an absolute path so that restarts use the same store. Reads are
public. Set `AETHEL_HUB_TOKEN` to require a bearer token for writes. The Hub reads allowlisted
settings from `.env`, and process environment values take precedence. [.env.example](../.env.example)

Check status at `/ops` or `/api/v1/health`. The REST reference is at `/api` and the schema is
at `/openapi.json`. For exact stored object bytes, use
`GET /api/v1/objects/{kind}/{object_hash}`.

## Configure provenance

```bash
python -m pip install -e '.[provenance]'
```

Set `AETHEL_CHAIN_RPC` and `AETHEL_CHAIN_ID` for the target network. Give each independent Hub
log its own contract and 32-byte hexadecimal `AETHEL_LOG_ID`. Keep the log ID and confirmed
contract address together in the deployment configuration. Changing that identity requires
migrating the worker state and verifier configuration.

Keep `AETHEL_ANCHOR_KEY` in the worker environment. For Pinata, supply `AETHEL_PINATA_JWT`
to the worker and configure the IPFS gateways for retrieval. For local Kubo, set
`AETHEL_PINNING_BACKEND=kubo`, `AETHEL_PINNING_ENDPOINT=http://127.0.0.1:5001`, and
`AETHEL_IPFS_GATEWAY=http://127.0.0.1:8080/ipfs`. Keep the Kubo administration API private.
Remote pinning and gateway URLs use HTTPS.

Run `aethel provenance deploy` with the worker environment active. If deployment is pending,
rerun the command to reconcile the saved transaction. Set `AETHEL_ANCHOR_CONTRACT` to the
confirmed address before running a sync cycle.

```bash
aethel provenance sync
aethel provenance status
```

`sync` attempts both IPFS mirroring and checkpoint publication. Run `mirror` or `anchor`
separately to retry one operation. Use `--data-dir` on worker commands to select a different
Hub store explicitly.

## Independent verification

Use `aethel provenance verify <commit>` with `--rpc`, `--chain-id`, `--contract`, and
`--log-id` from a trusted source independent of the Hub. Pass `--bundle <file>` with the
bundle downloaded from the commit page, or use `--hub <url>` to retrieve it.

The verifier checks the commit's position, deployed contract bytecode, confirmation depth, and
earlier checkpoint roots against a sampled canonical chain tip. Bundles support up to 100,000
leaves and verification supports up to 1,024 checkpoints. The contract owner can publish
increasing checkpoint sizes. Ownership transfers require nomination and acceptance.

Use `aethel provenance fetch-blob <sha256> --cid <cid> --gateway <url> --output <new-file>`
to verify an IPFS adapter copy by SHA-256. Repeat `--gateway` for fallbacks. IPFS mirrors store
individual adapter blobs. Use `aethel clone` for repository history.

## Deployment files

The templates provide separate systemd units for the Hub and worker, a 15-minute worker timer,
and a Caddy reverse proxy. [Deployment templates](../deploy/)

- Install the checkout and virtual environment at `/opt/aethel`.
- Create service users `aethel` and `aethel-worker` with the shared `aethel` group.
- Set `AETHEL_HUB_DATA=/var/lib/aethel`. Give the directory shared group write access and
  the setgid bit. Existing mutable state also needs group write access.
- Store shared settings in `/etc/aethel/hub.env` and signing and pinning credentials in
  `/etc/aethel/worker.env`. Use root-owned mode-0600 files. systemd reads them before changing user.
- Configure DNS and `AETHEL_PUBLIC_HOST` for Caddy. Bind the Hub to `127.0.0.1:8000` behind HTTPS.
- Start the Hub and run the worker once before enabling the timer. Monitor `/api/v1/health`
  and the worker service for sustained failures.

Set a confirmation threshold appropriate to the chain. The Hub refreshes cached verdicts and
checks that the sampled tip remains canonical before reporting confirmation.

## Retry and recovery behavior

| Failure | Action |
| --- | --- |
| Hub appears empty after restart | Confirm `AETHEL_HUB_DATA` points to the original store. |
| Incomplete log record | Stop writers, back up the store, and recover the trailing record against verified history. |
| Broadcast timeout or missing receipt | Rerun the same operation. The worker reuses signed bytes or recovers the receipt from the chain. |
| Too few confirmations | Wait for the configured depth and retry. |
| Wrong chain, contract bytecode, or log ID | Check RPC and deployment identity against trusted settings. |
| Earlier checkpoint root differs | Investigate the log prefix against a verified backup. |
| Pin succeeded and gateway retrieval failed | Retry with the saved CID. Use a dedicated gateway if a shared one is rate-limited. |
| Wrong bytes or oversized response | Retry against a different gateway. Existing output stays intact. |

Use one signing worker per wallet. An externally replaced nonce or reverted transaction needs
operator inspection. Confirm the lock owner has exited before clearing a stale worker lock.
Preserve nonce state and signed transaction records so the next run can reconcile them.

For a backup, stop the Hub and worker, including the worker timer, and copy the entire store.
Keep the database, objects, refs, `log.jsonl`, and `anchors.jsonl` together. An online backup
requires a coherent object, ref, and log snapshot plus a SQLite backup. Store the worker
environment and trusted chain configuration separately. After restoring, rehash the objects
and verify the anchored prefix against the configured RPC.

## Model releases

Use Python 3.13, Docker, kind and kubectl for the local pilot. Run the commands from the
checkout root in an activated virtual environment. The two CPU images contain the Hub and
the release runtime. MLflow and inference use the same release image.

```bash
python -m pip install 'torch==2.15.0' --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e '.[ml,hub,release]'
bash scripts/deploy-kind.sh
```

In two separate terminals, forward the control services:

```bash
kubectl --context kind-aethel -n aethel port-forward svc/mlflow 15000:5000
kubectl --context kind-aethel -n aethel port-forward svc/hub 18000:8000
```

Leave both forwards running. In the checkout terminal, run the pilot on a fresh cluster.

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:15000
export AETHEL_HUB_URL=http://127.0.0.1:18000
export AETHEL_HUB_TOKEN="$(kubectl --context kind-aethel -n aethel get secret hub-auth -o jsonpath='{.data.AETHEL_HUB_TOKEN}' | base64 -d)"
bash scripts/verify-release.sh
```

The script trains two seeds, publishes the snapshots, verifies promotion and rollback, and
checks the registry alias and Hub branch after restarting their pods. It writes the prediction
responses, benchmark and post-restart identities to `.demo/release/`. Restart the port-forwards
after this check.

The December 9, 2026 manual run tested source commit `8118b9c` on kind. The rollout served all
1,000 requests at concurrency 8 with 100.2 ms p50, 197.2 ms p95 and 43.2 successful requests per
second on an AMD EPYC 7763 runner. Training both seeds through the first served prediction took
20 minutes 5 seconds. [CI run #11](https://github.com/hs-sathwikhs/Aethel/actions/runs/48225448853)
[Release evidence](https://github.com/hs-sathwikhs/Aethel/actions/runs/48225448853/artifacts/16248901502)

### Release contract

1. Training records the base SHA, split fingerprint, parameters and metrics in MLflow when
   `MLFLOW_TRACKING_URI` is set. Committing links the run to an immutable Aethel digest.
2. From the model repository, run `aethel promote <digest> --name aethel-sst2`. Validation
   accuracy and macro-F1 must each reach 0.80. For replacement, each can drop at most 0.005
   against the champion on the identical validation specification. If the digest still passes
   the gate, registering it again returns its existing version number.
3. Each pyfunc package carries the pinned base and tokenizer, safetensors adapter, label
   mapping, input signature and runtime versions. It accepts a string column named `text`
   and returns `label` and `score`. Evaluation and serving share the model loader.
4. Run `python scripts/rollout.py VERSION` from the project checkout with the forwarded
   tracking URI. The Deployment starts two replicas using the numbered version. A prediction
   through the Kubernetes Service must return that version and digest before the alias moves.
5. Send `POST /v1/predict` with `{"texts":["A lovely film."]}`. Each request accepts 1 to 32
   nonempty texts of up to 512 characters. The response includes the model name, version,
   commit and a prediction per text. `/healthz`, `/readyz` and `/metrics` report process
   health, loaded identity and Prometheus telemetry.

### Recovery

| Symptom | Action |
| --- | --- |
| Candidate misses a floor or exceeds the tolerance | Inspect the validation metrics in the run. Keep the serving version and train another candidate on the same split. |
| Split fingerprints differ | Restore the original dataset, label mapping and split seed before comparing versions. |
| Pods cannot load the version | Check `kubectl --context kind-aethel -n aethel logs deploy/inference` and the MLflow PVC. A failed rollout restores the previous deployment. |
| Requests fail as old pods terminate | Check the inference Deployment's `minReadySeconds` and `preStop` hook. Inspect endpoint readiness and termination during a rollout with `kubectl --context kind-aethel -n aethel get endpointslice -l kubernetes.io/service-name=inference -w -o yaml`. |
| A verified release needs to be restored | Run `python scripts/rollout.py PREVIOUS_VERSION --rollback`. A Service prediction verifies the restored identity. |
| A rollout was killed midway | Compare Deployment version and registry alias, recover the last verified version, and clear `aethel-rollout-lock` only after confirming its owner has stopped. |

The benchmark sends independent requests from the Hub pod to the inference Service. Its
latency percentiles cover successful predictions. The report also records errors, versions,
concurrency and successful throughput. Local kind timings describe that machine and workload.

### Developer template and input monitoring

With an endpoint running, forward `svc/inference` to `18080:8080` in the `aethel` namespace.
Run `pipx run --spec cookiecutter==2.7.1 cookiecutter templates/classifier --no-input`, then
`make -s -C sentiment-pilot predict`. A generated project also provides a training config
for a labeled `reviews.csv` and targets for initialization, training and registration.
CI run #11 measured 373 ms from template generation to the first verified prediction with
prerequisites installed and inference already running. [Pilot measurements](../README.md#kubernetes-rollout)

The pilot installs Prometheus with `kubectl --context kind-aethel apply -k deploy/monitoring`.
It scrapes each inference pod separately. The input alert compares the share of texts at least
128 characters long with that package's training reference. It fires after a difference greater
than 20 percentage points persists for 15 seconds, with at least 50 observations in two minutes.
The pilot submits a shifted batch and saves the firing alert to `drift.json`.
