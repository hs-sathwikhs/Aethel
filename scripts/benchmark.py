"""Send prediction traffic through the inference Service from an in-cluster client."""

import argparse
import json
import math
import platform
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def predict(url):
    request = urllib.request.Request(url, data=b'{"texts":["A lovely film."]}',
                                     headers={"Content-Type": "application/json"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            version = json.load(response)["version"]
        return time.monotonic() - start, version
    except (OSError, ValueError, KeyError) as exc:
        return None, type(getattr(exc, "reason", exc)).__name__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://inference:8080/v1/predict")
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--until-version", help="Continue until this version answers or six minutes elapse")
    args = parser.parse_args()
    if min(args.requests, args.concurrency) < 1:
        parser.error("Requests and concurrency must be positive")
    times, versions, errors = [], Counter(), Counter()
    started = time.monotonic()
    sent = 0
    with ThreadPoolExecutor(args.concurrency) as pool:
        while sent < args.requests or (args.until_version and args.until_version not in versions):
            count = min(args.concurrency, args.requests - sent) if sent < args.requests else args.concurrency
            for seconds, result in pool.map(predict, [args.url] * count):
                if seconds is None:
                    errors[result] += 1
                else:
                    times.append(seconds * 1000)
                    versions[result] += 1
            if not sent:
                print("First batch finished", file=sys.stderr, flush=True)
            sent += count
            if time.monotonic() - started >= 360:
                break
    elapsed = time.monotonic() - started
    times.sort()
    cpu = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")), platform.machine())
    print(json.dumps({
        "requests": sent, "concurrency": args.concurrency, "versions": versions, "errors": errors,
        "cpu": cpu, "elapsed_seconds": elapsed, "texts_per_request": 1,
        "successful_requests_per_second": len(times) / elapsed,
        **{f"p{p}_ms": times[math.ceil(len(times) * p / 100) - 1] if times else None for p in (50, 95)},
    }, indent=2))
    return int(bool(errors) or sent < args.requests or bool(args.until_version and args.until_version not in versions))


if __name__ == "__main__":
    sys.exit(main())
