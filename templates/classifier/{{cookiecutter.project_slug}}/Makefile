export MLFLOW_TRACKING_URI ?= http://127.0.0.1:15000
INFERENCE_URL ?= http://127.0.0.1:18080

.PHONY: init train register predict
init:
	aethel init --model distilbert/distilbert-base-uncased

train:
	aethel train --config train.yaml
	aethel commit -m "Train sentiment adapter" --require-evaluation

register:
	aethel promote main --name {{ cookiecutter.registry_name }}

predict:
	curl -fsS "$(INFERENCE_URL)/v1/predict" -H 'Content-Type: application/json' -d '{"texts":["A lovely film."]}'
