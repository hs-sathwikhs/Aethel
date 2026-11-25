#!/usr/bin/env bash
# End-to-end pilot on a disposable kind-aethel cluster with the two port-forwards in the guide.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
pilot=${1:-"$root/.demo/release"}
mkdir -p "$pilot"
pilot=$(cd "$pilot" && pwd)
k=(kubectl --context kind-aethel -n aethel)
wait_for_services() {
  # A ready pod can precede Service routing from the client.
  "${k[@]}" exec -i deploy/hub -- python - "$@" <<'PY'
import sys, time
from urllib.request import urlopen
for url in sys.argv[1:]:
    for attempt in range(30):
        try:
            with urlopen(url, timeout=3):
                break
        except OSError:
            if attempt == 29:
                raise
            time.sleep(1)
PY
}
if [[ ! -f "$pilot/models.json" ]]; then
  started=$(date +%s)
  python "$root/scripts/prepare_review_models.py" --dir "$pilot" --samples 5000 --epochs 2
fi
cd "$pilot/work"
readarray -t snapshots < <(python -c 'import json; print(*(r["commit"] for r in json.load(open("../models.json"))["runs"]), sep="\n")')
aethel push --repo distilbert-sst2 --remote "${AETHEL_HUB_URL:?Set the forwarded Hub URL}"
first=$(aethel promote "${snapshots[0]}")
python "$root/scripts/rollout.py" "$first" > "$pilot/first.json"
if [[ -n "${started:-}" ]]; then
  echo "{\"two_seed_pilot_to_first_prediction_seconds\": $(( $(date +%s) - started ))}" > "$pilot/timing.json"
fi
second=$(aethel promote "${snapshots[1]}")
test "$second" = "$(aethel promote "${snapshots[1]}")"
"${k[@]}" exec -i deploy/hub -- python - --until-version "$second" < "$root/scripts/benchmark.py" \
  > "$pilot/benchmark.json" 2> "$pilot/traffic.log" &
traffic=$!
trap 'kill "$traffic" 2>/dev/null || true' EXIT
for _ in {1..60}; do
  grep -q 'First batch finished' "$pilot/traffic.log" && break
  kill -0 "$traffic" && sleep 1
done
grep -q 'First batch finished' "$pilot/traffic.log"
python "$root/scripts/rollout.py" "$second" > "$pilot/second.json"
traffic_status=0
wait "$traffic" || traffic_status=$?
trap - EXIT
if ! aethel promote "${snapshots[0]}" > "$pilot/previous-gate.log" 2>&1; then
  grep 'Gate rejected' "$pilot/previous-gate.log"
fi
python - "$first" "$second" <<'PY' || traffic_status=1
import json, sys
report = json.load(open("../benchmark.json"))
assert set(sys.argv[1:]) == set(report["versions"]) and not report["errors"], report
print(json.dumps(report, indent=2))
PY
python "$root/scripts/rollout.py" "$first" --rollback > "$pilot/rollback.json"
python "$root/scripts/rollout.py" "$second" > "$pilot/restored.json"
"${k[@]}" apply -k "$root/deploy/monitoring"
"${k[@]}" rollout status deploy/prometheus --timeout=4m
wait_for_services http://prometheus:9090/-/ready
"${k[@]}" exec -i deploy/hub -- python - > "$pilot/drift.json" <<'PY'
import json, time, urllib.request
def get(path):
    with urllib.request.urlopen("http://prometheus:9090/api/v1/" + path, timeout=5) as r:
        return json.load(r)["data"]
for _ in range(40):
    targets = get("targets")["activeTargets"]
    if len(targets) >= 2 and all(t["health"] == "up" for t in targets):
        break
    time.sleep(2)
else:
    raise SystemExit("Prometheus could not scrape both inference replicas")
time.sleep(6)
batch = json.dumps({"texts": ["A long review. " * 15] * 32}).encode()
for _ in range(12):
    request = urllib.request.Request("http://inference:8080/v1/predict", data=batch,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        response.read()
for _ in range(45):
    alerts = [a for a in get("alerts")["alerts"] if a["labels"]["alertname"] == "AethelInputLengthShift"]
    if any(a["state"] == "firing" for a in alerts):
        print(json.dumps(alerts))
        break
    time.sleep(2)
else:
    raise SystemExit("The shifted input batch did not trigger the alert")
PY
"${k[@]}" rollout restart deploy/mlflow deploy/hub
for service in mlflow hub; do
  "${k[@]}" rollout status "deploy/$service" --timeout=5m
done
wait_for_services http://mlflow:5000/health http://hub:8000/api/v1/health
"${k[@]}" exec -i deploy/hub -- python - "$second" "${snapshots[1]}" > "$pilot/persistence.json" <<'PY'
import json, sys, urllib.request
def get(url):
    with urllib.request.urlopen(url, timeout=30) as reply:
        return json.load(reply)
model = get("http://mlflow:5000/api/2.0/mlflow/registered-models/alias?name=aethel-sst2&alias=champion")
version = str(model["model_version"]["version"])
snapshot = get("http://hub:8000/api/v1/repos/distilbert-sst2")["branches"]["main"]
assert (version, snapshot) == tuple(sys.argv[1:])
print(json.dumps({"champion_version": version, "hub_snapshot": snapshot}))
PY
exit "$traffic_status"
