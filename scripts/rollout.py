"""Deploy a numbered version, verify a Service prediction, then move champion."""

import argparse
import json
import os
import subprocess
import time

from mlflow import MlflowClient

from aethel.release import check_gate, current_champion


def kube(*args):
    return subprocess.run(["kubectl", "--context", "kind-aethel", "-n", "aethel", *args],
                          text=True, stdout=subprocess.PIPE, check=True).stdout


def deploy(version, replicas):
    if not replicas:
        kube("scale", "deploy/inference", "--replicas=0")
    kube("set", "env", "deploy/inference", f"MODEL_VERSION={version}")
    kube("scale", "deploy/inference", f"--replicas={replicas}")
    kube("rollout", "status", "deployment/inference", "--timeout=6m")


def rollout(version, rollback=False):
    name = kube("get", "cm", "aethel-settings", "-o", "jsonpath={.data.MODEL_NAME}")
    client = MlflowClient()
    candidate = client.get_model_version(name, version)
    previous = current_champion(client, name)
    if rollback:
        if candidate.tags.get("deployed") != "true":
            raise ValueError("Rollback requires a previously verified release")
    else:
        check_gate(candidate.tags, previous.tags if previous else None)
    deployment = json.loads(kube("get", "deploy", "inference", "-o", "json"))["spec"]
    env = deployment["template"]["spec"]["containers"][0].get("env", [])
    old_version = next((item["value"] for item in env if item["name"] == "MODEL_VERSION"), "0")
    try:
        deploy(version, 2)
        probe = ("import httpx; print(httpx.post('http://inference:8080/v1/predict', "
                 "json={'texts':['A lovely film.']}, timeout=15).raise_for_status().text)")
        for _ in range(8):
            try:
                served = json.loads(kube("exec", "deploy/hub", "--", "python", "-c", probe))
                identity = (served["name"], served["version"], served["commit"])
                if identity == (name, version, candidate.tags["aethel.commit"]) and served["predictions"][0]["label"]:
                    break
            except subprocess.CalledProcessError:
                pass
            time.sleep(1)
        else:
            raise ValueError("The Service did not return a prediction from the requested snapshot")
        client.set_model_version_tag(name, version, "deployed", "true")
        client.set_registered_model_alias(name, "champion", version)
    except BaseException:
        deploy(old_version, deployment["replicas"])
        active = current_champion(client, name)
        if active and str(active.version) == version and (not previous or str(previous.version) != version):
            if previous:
                client.set_registered_model_alias(name, "champion", previous.version)
            else:
                client.delete_registered_model_alias(name, "champion")
        raise
    print(json.dumps(served))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", type=int)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        parser.error("Set MLFLOW_TRACKING_URI to the cluster registry")
    kube("create", "configmap", "aethel-rollout-lock")
    try:
        rollout(str(args.version), args.rollback)
    finally:
        kube("delete", "configmap", "aethel-rollout-lock")
