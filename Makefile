.DEFAULT_GOAL := test
PYTHON ?= build/venv/bin/python
REPEAT ?= 1
B1_OUT ?= build/b1

.PHONY: test bench-core bench-extended bench-challenge bench-dev bench-final bench-scale bench-audit

test:
	$(PYTHON) -m unittest discover -s tests -v

bench-core bench-extended bench-challenge bench-dev bench-final:
	$(PYTHON) -m loopinv.b1 $(if $(filter bench-extended,$@),extended-dev,$(@:bench-%=%)) --output-dir "$(B1_OUT)" --repeat $(REPEAT)

bench-scale:
	$(PYTHON) -m loopinv.scale --output-dir "$(B1_OUT)/scale" --repeat $(REPEAT)

bench-audit:
	$(PYTHON) -m loopinv.b1_audit --results "$(B1_OUT)" --output "$(B1_OUT)/audit.json"
