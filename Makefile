.DEFAULT_GOAL := test
PYTHON ?= build/venv/bin/python
REPEAT ?= 1
B1_OUT ?= build/b1
B2_OUT ?= build/b2/results
WORKERS ?= 8
B2_MANIFEST := benchmarks/b2/b2-dev.json
B22_OUT ?= build/b22
M41_OUT ?= build/m41
M41_FINAL_MS ?= 8000
M42_OUT ?= build/m42
M42_PROGRESS ?= build/m42/progress

.PHONY: test bench-core bench-extended bench-challenge bench-dev bench-final bench-scale bench-audit bench-b2 bench-b2-audit

test:
	$(PYTHON) -m unittest discover -s tests -v

bench-core bench-extended bench-challenge bench-dev bench-final:
	$(PYTHON) -m loopinv.b1 $(if $(filter bench-extended,$@),extended-dev,$(@:bench-%=%)) --output-dir "$(B1_OUT)" --repeat $(REPEAT)

bench-scale:
	$(PYTHON) -m loopinv.scale --output-dir "$(B1_OUT)/scale" --repeat $(REPEAT)

bench-audit:
	$(PYTHON) -m loopinv.b1_audit --results "$(B1_OUT)" --output "$(B1_OUT)/audit.json"

bench-b2:
	$(PYTHON) -m loopinv.spacer_benchmark --manifest $(B2_MANIFEST) --output-dir "$(B2_OUT)" --independent-constants --workers $(WORKERS)
	$(PYTHON) -m loopinv.m33_report --single B2 --results "$(B2_OUT)"
	$(MAKE) bench-b2-audit

bench-b2-audit:
	$(PYTHON) -m loopinv.b1_audit --manifest $(B2_MANIFEST) --results "$(B2_OUT)" --output build/b2/audit.json

.PHONY: golem-setup bench-b22 bench-b22-time bench-b22-audit

golem-setup:
	$(PYTHON) -m loopinv.golem

bench-b22: golem-setup
	$(PYTHON) -m loopinv.spacer_benchmark --manifest $(B2_MANIFEST) --output-dir "$(B22_OUT)/existing" --independent-constants --workers $(WORKERS) --timeout-ms 10000
	$(PYTHON) -m loopinv.b22 golem --output-dir "$(B22_OUT)" --workers $(WORKERS)
	$(PYTHON) -m loopinv.b22 ice-dt --output-dir "$(B22_OUT)" --workers $(WORKERS)
	$(PYTHON) -m loopinv.b22_report --results "$(B22_OUT)" --output-dir "$(B22_OUT)"

bench-b22-time:
	$(PYTHON) -m loopinv.b22 ice-dt-time --output-dir "$(B22_OUT)" --workers $(WORKERS)
	$(PYTHON) -m loopinv.b22_report --results "$(B22_OUT)" --output-dir "$(B22_OUT)" --with-time-only

bench-b22-audit:
	$(PYTHON) -m loopinv.b22_report --results "$(B22_OUT)" --output-dir build/b22/audit $(if $(wildcard $(B22_OUT)/ice-dt-time/config.json),--with-time-only)

.PHONY: bench-m41 bench-m41-audit

bench-m41:
	$(PYTHON) -m loopinv.m41 --workers $(WORKERS) --output-dir "$(M41_OUT)" --final-ms $(M41_FINAL_MS)
	$(PYTHON) -m loopinv.m41_report --results "$(M41_OUT)" --output-dir "$(M41_OUT)"

bench-m41-audit:
	$(PYTHON) -m loopinv.m41_report --results "$(M41_OUT)" --output-dir build/m41/recheck

.PHONY: bench-m42 bench-m42-audit bench-m42-repeat bench-m42-repeat-audit

bench-m42:
	$(PYTHON) -m loopinv.m42 --workers $(WORKERS) --output-dir "$(M42_OUT)"
	$(PYTHON) -m loopinv.m42_report --results "$(M42_OUT)" --output-dir "$(M42_OUT)"

bench-m42-audit:
	$(PYTHON) -m loopinv.m42_report --results "$(M42_OUT)" --output-dir build/m42/recheck

M42_REPEAT ?= build/m42/serial

bench-m42-repeat:
	$(PYTHON) -m loopinv.m42 --workers 1 --changes-from "$(M42_OUT)" --output-dir "$(M42_REPEAT)"
	$(PYTHON) -m loopinv.m42_report --changes-from "$(M42_OUT)" --results "$(M42_REPEAT)" --output-dir "$(M42_REPEAT)"

bench-m42-repeat-audit:
	$(PYTHON) -m loopinv.m42_report --changes-from "$(M42_OUT)" --results "$(M42_REPEAT)" --output-dir build/m42/recheck-serial

.PHONY: bench-m42-progress

bench-m42-progress:
	$(PYTHON) -m loopinv.m42 --workers $(WORKERS) --followup --output-dir "$(M42_PROGRESS)"
	$(PYTHON) -m loopinv.m42_report --results "$(M42_PROGRESS)" --output-dir "$(M42_PROGRESS)"
