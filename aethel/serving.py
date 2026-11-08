"""Serve one immutable MLflow model version on CPU."""

import os
from contextlib import asynccontextmanager
from threading import Lock
from time import monotonic
from typing import Annotated

import mlflow
import pandas as pd
from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field, StringConstraints

requests = Counter("aethel_requests", "Prediction requests", ["status"])
latency = Histogram("aethel_request_seconds", "Prediction latency in seconds")
lengths = Counter("aethel_input_texts", "Input texts by character length", ["length"])
baseline = Gauge("aethel_training_long_text_rate", "Fraction of training texts with at least 128 characters")
inference_lock = Lock()


@asynccontextmanager
async def lifespan(app):
    name, version = os.environ["MODEL_NAME"], os.environ["MODEL_VERSION"]
    if not version.isdecimal() or int(version) < 1:
        raise ValueError("MODEL_VERSION must be a positive registry version")
    entry = mlflow.MlflowClient().get_model_version(name, version)
    model = mlflow.pyfunc.load_model(f"models:/{name}/{version}")
    metadata = model.metadata.metadata
    if metadata["aethel_commit"] != entry.tags["aethel.commit"]:
        raise ValueError("Model package and registry snapshot disagree")
    baseline.set(metadata["training_long_text_rate"])
    for bucket in ("long", "short"):
        lengths.labels(bucket)
    app.state.model = model
    app.state.release = {"name": name, "version": version, "commit": metadata["aethel_commit"]}
    yield


app = FastAPI(title="Aethel inference", lifespan=lifespan)


class Batch(BaseModel):
    texts: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]] = Field(
        min_length=1, max_length=32
    )


@app.middleware("http")
async def count_predictions(request: Request, call_next):
    if request.url.path != "/v1/predict":
        return await call_next(request)
    start = monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        requests.labels(str(status)).inc()
        latency.observe(monotonic() - start)


@app.get("/healthz")
def health():
    return {"status": "up"}


@app.get("/readyz")
def ready():
    return app.state.release


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/predict")
def predict(batch: Batch):
    with inference_lock:
        results = app.state.model.predict(pd.DataFrame({"text": batch.texts}))
    for text in batch.texts:
        lengths.labels("long" if len(text) >= 128 else "short").inc()
    return {**app.state.release, "predictions": results.to_dict(orient="records")}
