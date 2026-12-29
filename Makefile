.PHONY: test demo serve seed docker-build

test:
	PYTHONPATH=src python3 -m unittest discover -s tests -v

demo:
	python3 scripts/demo.py

serve:
	PYTHONPATH=src python3 -m log_anomaly_detector serve

seed:
	PYTHONPATH=src python3 -m log_anomaly_detector seed --db log-anomaly.db

docker-build:
	docker build -t log-anomaly-detector .
