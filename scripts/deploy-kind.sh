#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! kind get clusters | grep -qx aethel; then
  kind create cluster --name aethel --wait 2m
fi
k=(kubectl --context kind-aethel -n aethel)
tag=$(git rev-parse --short HEAD)
for target in hub release; do
  docker build --target "$target" -t "aethel-$target:$tag" .
  kind load docker-image --name aethel "aethel-$target:$tag"
done
if ! "${k[@]}" get namespace aethel >/dev/null 2>&1; then
  "${k[@]}" create namespace aethel
fi
if ! "${k[@]}" get secret hub-auth >/dev/null 2>&1; then
  python3 -c 'import os, secrets, sys; sys.stdout.write(os.getenv("AETHEL_HUB_TOKEN") or secrets.token_urlsafe(32))' |
    "${k[@]}" create secret generic hub-auth --from-file=AETHEL_HUB_TOKEN=/dev/stdin
fi
sed "s/:local/:$tag/g" deploy/kind/services.yaml | "${k[@]}" apply -f -
inference=$(sed "s/:local/:$tag/g" deploy/kind/inference.yaml)
if "${k[@]}" get deploy inference >/dev/null 2>&1; then
  # The release command owns the replica count and model version.
  printf '%s\n' "$inference" | "${k[@]}" apply -f -
else
  printf '%s\n' "$inference" | kubectl patch --local -f - --type merge -p '{"spec":{"replicas":0}}' -o yaml |
    "${k[@]}" create -f -
fi
for service in mlflow hub inference; do
  "${k[@]}" rollout status "deployment/$service" --timeout=5m
done
