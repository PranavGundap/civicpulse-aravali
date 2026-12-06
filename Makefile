.PHONY: ingest validate dashboard pipeline test

ingest:
	python -m src.ingest

validate:
	python -m src.validate

dashboard:
	streamlit run src/app.py

pipeline: ingest validate
	@echo "Full data pipeline rebuild completed."

test:
	pytest