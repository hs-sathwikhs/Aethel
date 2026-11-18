FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/tmp USER=aethel
WORKDIR /app
COPY pyproject.toml README.md ./
COPY aethel aethel
COPY hub hub

FROM base AS hub
RUN pip install '.[hub]'
USER 1000:1000
CMD ["python", "-m", "hub"]

FROM base AS release
RUN pip install 'torch==2.15.0' --index-url https://download.pytorch.org/whl/cpu \
    && pip install '.[hub,ml,release]'
ENV OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false MLFLOW_DISABLE_TELEMETRY=true
USER 1000:1000
CMD ["uvicorn", "aethel.serving:app", "--host", "0.0.0.0", "--port", "8080"]
