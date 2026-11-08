"""MLflow model entry point, loaded from source with its pinned artifacts."""

import json
from pathlib import Path

import mlflow
import pandas as pd
import torch


class Adapter(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        from inference import load_model_for_evaluation

        adapter = Path(context.artifacts["adapter"])
        info = json.loads((adapter / "training_info.json").read_text())
        self.labels = info["label_names"]
        self.max_length = info["max_length"]
        self.model, self.tokenizer = load_model_for_evaluation(adapter, base_path=context.artifacts["base"])

    def predict(self, context, model_input, params=None):
        tokens = self.tokenizer(model_input["text"].tolist(), padding=True, truncation=True,
                                max_length=self.max_length, return_tensors="pt")
        with torch.inference_mode():
            scores, labels = self.model(**tokens).logits.softmax(-1).max(-1)
        return pd.DataFrame({"label": [self.labels[i] for i in labels.tolist()], "score": scores.tolist()})


mlflow.models.set_model(Adapter())
