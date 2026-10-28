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
