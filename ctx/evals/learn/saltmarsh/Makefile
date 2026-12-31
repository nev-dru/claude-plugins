PY ?= python3

.PHONY: test gen check-schema check-catalog check-units clean

test:
	$(PY) -m unittest discover -s tests -q

gen:
	$(PY) tools/gen_fields.py

check-schema:
	$(PY) tools/check_schema.py

check-catalog:
	$(PY) tools/check_catalog.py

check-units:
	$(PY) tools/check_units.py

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
