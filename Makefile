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
M42BC_OUT ?= build/m42bc
M43_OUT ?= build/m43
M44_OUT ?= build/m44
M5_OUT ?= build/m5
M6_OUT ?= build/m6
M63_OUT ?= build/m63
GENERALIZATION_OUT ?= build/generalization
HELDOUT_OUT ?= build/heldout
FALSIFICATION_OUT ?= build/falsification
REACHABILITY_OUT ?= build/reachability
GUIDANCE_OUT ?= build/guidance
DEPTH_OUT ?= build/depth
RELATION_OUT ?= build/relation
ACCEL_OUT ?= build/acceleration
SCHEDULING_OUT ?= build/scheduling
PIECEWISE_OUT ?= build/piecewise
PERIODIC_OUT ?= build/periodic
PERIODIC_WORKERS ?= 4
STRIDE_OUT ?= build/stride
STRIDE_WORKERS ?= 4
QUADRATIC_OUT ?= build/quadratic
QUADRATIC_WORKERS ?= 4
GUIDANCE_WORKERS ?= 12
M5_FLAGS ?=
M5_SUBDIR = $(if $(filter --phase,$(M5_FLAGS)),/phase,$(if $(filter --followup,$(M5_FLAGS)),/followup))
M44_FLAGS ?=
M44_SUBDIR = $(if $(findstring --followup,$(M44_FLAGS)),/followup)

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

.PHONY: bench-guidance bench-guidance-audit
bench-guidance:
	$(PYTHON) -m evaluation.history_run --workers $(WORKERS) --output-dir "$(GUIDANCE_OUT)"
	$(PYTHON) -m evaluation.guidance --workers $(GUIDANCE_WORKERS) --output-dir "$(GUIDANCE_OUT)"
	$(PYTHON) -m evaluation.guidance_report --results "$(GUIDANCE_OUT)"

bench-guidance-audit:
	$(PYTHON) -m evaluation.guidance_report --results benchmarks/guidance --output-dir build/guidance/recheck
	@set -e; for file in RESULTS.md graphs.csv audit.json; do \
		cmp "benchmarks/guidance/$$file" "build/guidance/recheck/$$file"; \
	done

.PHONY: bench-depth bench-depth-audit bench-depth-serial
bench-depth:
	$(PYTHON) -m evaluation.guidance --depth --workers $(GUIDANCE_WORKERS) --output-dir "$(DEPTH_OUT)"
	$(PYTHON) -m evaluation.guidance_report --results "$(DEPTH_OUT)"

bench-depth-audit:
	$(PYTHON) -m evaluation.guidance_report --results benchmarks/depth --output-dir build/depth/recheck
	@set -e; for file in RESULTS.md graphs.csv audit.json; do \
		cmp "benchmarks/depth/$$file" "build/depth/recheck/$$file"; \
	done

bench-depth-serial:
	$(PYTHON) -m evaluation.guidance_probe --depth --fallback --workers 1 --output "$(DEPTH_OUT)/probe-serial.json" \
		aeval/split_47_b aeval/split_49_b

.PHONY: bench-relation bench-relation-audit bench-relation-serial
bench-relation:
	$(PYTHON) -m evaluation.guidance --relation --workers $(GUIDANCE_WORKERS) --output-dir "$(RELATION_OUT)"
	$(PYTHON) -m evaluation.guidance_report --results "$(RELATION_OUT)"

bench-relation-audit:
	$(PYTHON) -m evaluation.guidance_report --results benchmarks/relation --output-dir build/relation/recheck
	@set -e; for file in RESULTS.md graphs.csv audit.json; do \
		cmp "benchmarks/relation/$$file" "build/relation/recheck/$$file"; \
	done

bench-relation-serial:
	$(PYTHON) -m evaluation.guidance_probe --relation --fallback --workers 1 --output "$(RELATION_OUT)/probe-serial.json" \
		deep/reset_1000_b deep/reset_5000_b deep/reset_10000_b aeval/split_24_b aeval/split_49_b

.PHONY: bench-acceleration bench-acceleration-audit bench-acceleration-serial
bench-acceleration:
	$(PYTHON) -m evaluation.guidance --acceleration --workers $(GUIDANCE_WORKERS) --output-dir "$(ACCEL_OUT)"
	$(PYTHON) -m evaluation.guidance_report --results "$(ACCEL_OUT)"

bench-acceleration-audit:
	$(PYTHON) -m evaluation.guidance_report --results benchmarks/acceleration --output-dir build/acceleration/recheck
	@set -e; for file in RESULTS.md graphs.csv audit.json; do \
		cmp "benchmarks/acceleration/$$file" "build/acceleration/recheck/$$file"; \
	done

bench-acceleration-serial:
	$(PYTHON) -m evaluation.guidance_probe --acceleration --fallback --workers 1 --output "$(ACCEL_OUT)/probe-serial.json" \
		deep/linear_100000_b deep/phases_100000_b deep/reset_100000_b deep/stride_100000_b \
		aeval/split_04_b aeval/split_36_b aeval/split_43_b aeval/split_47_b aeval/split_48_b aeval/split_49_b aeval/split_52_b

.PHONY: bench-scheduling bench-scheduling-regression bench-scheduling-audit bench-scheduling-serial
bench-scheduling: SUITE = dev
bench-scheduling-regression: SUITE = regression
bench-scheduling bench-scheduling-regression:
	$(PYTHON) -m evaluation.scheduling $(SUITE) --workers $(WORKERS) --output-dir "$(SCHEDULING_OUT)"
	$(PYTHON) -m evaluation.scheduling_report --results "$(SCHEDULING_OUT)/$(SUITE)"

bench-scheduling-serial:
	$(PYTHON) -m evaluation.scheduling_probe --output "$(SCHEDULING_OUT)/serial.json"

bench-scheduling-audit:
	@set -e; for suite in dev regression; do \
		$(PYTHON) -m evaluation.scheduling_report --results "benchmarks/scheduling/$$suite" --output-dir "build/scheduling/recheck/$$suite"; \
		for file in RESULTS.md audit.json; do \
			cmp "benchmarks/scheduling/$$suite/$$file" "build/scheduling/recheck/$$suite/$$file"; \
		done; \
	done
	$(PYTHON) -m evaluation.scheduling_probe --check benchmarks/scheduling/serial.json

.PHONY: bench-piecewise bench-piecewise-regression bench-piecewise-serial bench-piecewise-audit
bench-piecewise: SUITE = dev
bench-piecewise-regression: SUITE = regression
bench-piecewise bench-piecewise-regression:
	$(PYTHON) -m evaluation.scheduling $(SUITE) --piecewise --workers $(WORKERS) --output-dir "$(PIECEWISE_OUT)"
	$(PYTHON) -m evaluation.piecewise_report --results "$(PIECEWISE_OUT)/$(SUITE)"

bench-piecewise-serial:
	$(PYTHON) -m evaluation.piecewise_recheck --results "$(PIECEWISE_OUT)/regression"
	$(PYTHON) -m evaluation.piecewise_recheck --results "$(PIECEWISE_OUT)/regression" --proof-only

bench-piecewise-audit:
	@set -e; for suite in dev regression; do \
		$(PYTHON) -m evaluation.piecewise_report --results "benchmarks/piecewise/$$suite" --output-dir "build/piecewise/recheck/$$suite"; \
		for file in RESULTS.md audit.json; do \
			cmp "benchmarks/piecewise/$$suite/$$file" "build/piecewise/recheck/$$suite/$$file"; \
		done; \
	done
	$(PYTHON) -m evaluation.piecewise_recheck --results benchmarks/piecewise/regression --replay
	$(PYTHON) -m evaluation.piecewise_recheck --results benchmarks/piecewise/regression --replay --proof-only

.PHONY: bench-periodic bench-periodic-regression bench-periodic-audit
bench-periodic: SUITE = dev
bench-periodic-regression: SUITE = regression
bench-periodic bench-periodic-regression:
	$(PYTHON) -m evaluation.scheduling $(SUITE) --periodic --workers $(PERIODIC_WORKERS) --output-dir "$(PERIODIC_OUT)"
	$(PYTHON) -m evaluation.periodic_report --results "$(PERIODIC_OUT)/$(SUITE)"

bench-periodic-audit:
	@set -e; for suite in dev regression; do \
		$(PYTHON) -m evaluation.periodic_report --results "benchmarks/periodic/$$suite" --output-dir "build/periodic/recheck/$$suite"; \
		for file in RESULTS.md audit.json; do \
			cmp "benchmarks/periodic/$$suite/$$file" "build/periodic/recheck/$$suite/$$file"; \
		done; \
	done

.PHONY: bench-stride bench-stride-regression bench-stride-audit
bench-stride: SUITE = dev
bench-stride-regression: SUITE = regression
bench-stride bench-stride-regression:
	$(PYTHON) -m evaluation.scheduling $(SUITE) --stride --workers $(STRIDE_WORKERS) --output-dir "$(STRIDE_OUT)"
	$(PYTHON) -m evaluation.stride_report --results "$(STRIDE_OUT)/$(SUITE)"

bench-stride-audit:
	@set -e; for suite in dev regression; do \
		$(PYTHON) -m evaluation.stride_report --results "benchmarks/stride/$$suite" --output-dir "build/stride/recheck/$$suite"; \
		for file in RESULTS.md audit.json; do \
			cmp "benchmarks/stride/$$suite/$$file" "build/stride/recheck/$$suite/$$file"; \
		done; \
	done

.PHONY: bench-quadratic bench-quadratic-regression bench-quadratic-audit
bench-quadratic: SUITE = dev
bench-quadratic-regression: SUITE = regression
bench-quadratic bench-quadratic-regression:
	$(PYTHON) -m evaluation.scheduling $(SUITE) --quadratic --workers $(QUADRATIC_WORKERS) --output-dir "$(QUADRATIC_OUT)"
	$(PYTHON) -m evaluation.quadratic_report --results "$(QUADRATIC_OUT)/$(SUITE)"

bench-quadratic-audit:
	@set -e; for suite in dev regression; do \
		$(PYTHON) -m evaluation.quadratic_report --results "benchmarks/quadratic/$$suite" --output-dir "build/quadratic/recheck/$$suite"; \
		for file in RESULTS.md audit.json; do \
			cmp "benchmarks/quadratic/$$suite/$$file" "build/quadratic/recheck/$$suite/$$file"; \
		done; \
	done

.PHONY: reachability-manifests bench-reachability bench-reachability-audit
reachability-manifests:
	$(PYTHON) -m evaluation.aeval --output-dir build/recheck-inputs/aeval
	$(PYTHON) -m evaluation.deep --output-dir build/recheck-inputs/deep-reachability
	@set -e; for file in benchmarks/aeval/*.json benchmarks/deep-reachability/*.json; do \
		cmp "$$file" "build/recheck-inputs/$${file#benchmarks/}"; \
	done

bench-reachability: golem-setup
	$(PYTHON) -m evaluation.reachability aeval --workers $(WORKERS) --output-dir "$(REACHABILITY_OUT)"
	$(PYTHON) -m evaluation.reachability deep --workers $(WORKERS) --output-dir "$(REACHABILITY_OUT)"
	$(PYTHON) -m evaluation.reachability_report --results "$(REACHABILITY_OUT)"

bench-reachability-audit:
	$(PYTHON) -m evaluation.reachability_report --results benchmarks/reachability --output-dir build/reachability/recheck
	@set -e; for file in RESULTS.md aeval/audit.json deep/audit.json aeval/decisions.csv deep/decisions.csv; do \
		cmp "benchmarks/reachability/$$file" "build/reachability/recheck/$$file"; \
	done

.PHONY: bench-falsification bench-falsification-audit falsification-manifest
falsification-manifest:
	$(PYTHON) -m evaluation.synthetic --output-dir build/synthetic-falsification
	@set -e; for file in manifest.json dev.json dev-references.json test.json test-references.json; do \
		cmp "benchmarks/synthetic-falsification/$$file" "build/synthetic-falsification/$$file"; \
	done

bench-falsification: falsification-manifest
	$(PYTHON) -m evaluation.falsification regression --output-dir "$(FALSIFICATION_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.falsification dev --output-dir "$(FALSIFICATION_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.falsification dev --output-dir "$(FALSIFICATION_OUT)/serial" --workers 1
	$(PYTHON) -m evaluation.falsification_report --results "$(FALSIFICATION_OUT)"

bench-falsification-audit: falsification-manifest
	$(PYTHON) -m evaluation.falsification_report --results benchmarks/falsification --output-dir build/falsification/recheck
	@set -e; for file in RESULTS.md regression/audit.json dev/audit.json serial/dev/audit.json; do \
		cmp "benchmarks/falsification/$$file" "build/falsification/recheck/$$file"; \
	done

.PHONY: chc26-fetch chc26-audit chc26-rebuild chc26-import-dev chc26-smoke-dev
chc26-import-dev:
	$(PYTHON) -m evaluation.chc_import --workers $(WORKERS)

chc26-smoke-dev:
	$(PYTHON) -m evaluation.chc_import --smoke --workers $(WORKERS)

chc26-fetch:
	$(PYTHON) -m evaluation.chc26_source --workers $(WORKERS)

chc26-audit:
	$(PYTHON) -m evaluation.chc26 --audit benchmarks/chc26

chc26-rebuild:
	$(PYTHON) -m evaluation.chc26
	@set -e; for file in manifest.json inventory.csv dev.set holdout.set prior.set RESULTS.md; do \
		cmp "benchmarks/chc26/$$file" "build/chc26/generated/$$file"; \
	done

CHC_DEV_OUT ?= build/chc26/baseline
CHC_DEV_WORKERS ?= 14
.PHONY: chc26-baseline-dev chc26-baseline-resume chc26-baseline-audit chc26-baseline-replay chc26-diagnose
chc26-baseline-dev: golem-setup
	$(PYTHON) -m evaluation.chc_baseline --workers $(CHC_DEV_WORKERS) --output "$(CHC_DEV_OUT)"
	$(PYTHON) -m evaluation.chc_report --from-run "$(CHC_DEV_OUT)" --archive "$(CHC_DEV_OUT)/report"

chc26-baseline-resume: golem-setup
	$(PYTHON) -m evaluation.chc_baseline --workers $(CHC_DEV_WORKERS) --output "$(CHC_DEV_OUT)" --resume
	$(PYTHON) -m evaluation.chc_report --from-run "$(CHC_DEV_OUT)" --archive "$(CHC_DEV_OUT)/report"

chc26-baseline-audit:
	$(PYTHON) -m evaluation.chc_report

chc26-baseline-replay:
	$(PYTHON) -m evaluation.chc_report --replay $(WORKERS)

chc26-diagnose: golem-setup
	$(PYTHON) -m evaluation.chc_diagnostics --run "$(CHC_DEV_OUT)" --output "$(CHC_DEV_OUT)/diagnostics.csv"

CHC_GAP_OUT ?= build/chc26/ice-gap-rerun

.PHONY: chc26-gap-dev chc26-gap-audit chc26-gap-replay
chc26-gap-dev:
	$(PYTHON) -m evaluation.chc_gap --workers $(CHC_DEV_WORKERS) --output "$(CHC_GAP_OUT)"
	$(PYTHON) -m evaluation.chc_gap_report --from-run "$(CHC_GAP_OUT)" --archive "$(CHC_GAP_OUT)/report" --workers $(WORKERS)

chc26-gap-audit:
	$(PYTHON) -m evaluation.chc_gap_report

chc26-gap-replay:
	$(PYTHON) -m evaluation.chc_gap_report --replay --workers $(WORKERS)

CHC_LAYERS_OUT ?= build/chc26/layers-rerun

.PHONY: chc26-layers-dev chc26-layers-resume chc26-layers-audit chc26-layers-replay
chc26-layers-resume: LAYERS_FLAGS = --resume
chc26-layers-dev chc26-layers-resume:
	$(PYTHON) -m evaluation.chc_layers --workers $(CHC_DEV_WORKERS) --output "$(CHC_LAYERS_OUT)" $(LAYERS_FLAGS)
	$(PYTHON) -m evaluation.chc_layers_report --from-run "$(CHC_LAYERS_OUT)" --archive "$(CHC_LAYERS_OUT)/report"

chc26-layers-audit:
	$(PYTHON) -m evaluation.chc_layers_report

chc26-layers-replay:
	$(PYTHON) -m evaluation.chc_layers_report --replay $(WORKERS)

CHC_PORTFOLIO_OUT ?= build/chc26/portfolio-rerun

.PHONY: chc26-portfolio-dev chc26-portfolio-resume chc26-portfolio-audit chc26-portfolio-replay
chc26-portfolio-resume: PORTFOLIO_FLAGS = --resume
chc26-portfolio-dev chc26-portfolio-resume:
	$(PYTHON) -m evaluation.chc_portfolio --workers $(CHC_DEV_WORKERS) --output "$(CHC_PORTFOLIO_OUT)" $(PORTFOLIO_FLAGS)
	$(PYTHON) -m evaluation.chc_portfolio_report --from-run "$(CHC_PORTFOLIO_OUT)" --archive "$(CHC_PORTFOLIO_OUT)/report"

chc26-portfolio-audit:
	$(PYTHON) -m evaluation.chc_portfolio_report

chc26-portfolio-replay:
	$(PYTHON) -m evaluation.chc_portfolio_report --replay $(WORKERS)

CHC_NATIVE_OUT ?= build/chc26/native-gap-rerun
.PHONY: chc26-native-gap-dev chc26-native-gap-audit chc26-native-gap-replay
chc26-native-gap-dev: golem-setup
	$(PYTHON) -m evaluation.chc_native_gap --output "$(CHC_NATIVE_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_native_language --output "$(CHC_NATIVE_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_native_models --output "$(CHC_NATIVE_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_native_report --from-run "$(CHC_NATIVE_OUT)" --archive "$(CHC_NATIVE_OUT)/report" --workers $(WORKERS)

chc26-native-gap-audit:
	$(PYTHON) -m evaluation.chc_native_report

chc26-native-gap-replay:
	$(PYTHON) -m evaluation.chc_native_report --replay --workers $(WORKERS)

CHC_GUARDED_OUT ?= build/chc26/guarded-rerun
.PHONY: chc26-guarded-dev chc26-guarded-resume chc26-guarded-audit chc26-guarded-replay
chc26-guarded-resume: GUARDED_FLAGS = --resume
chc26-guarded-dev chc26-guarded-resume:
	$(PYTHON) -m evaluation.chc_guarded --output "$(CHC_GUARDED_OUT)" --workers $(CHC_DEV_WORKERS) $(GUARDED_FLAGS)
	$(PYTHON) -m evaluation.chc_guarded_report --from-run "$(CHC_GUARDED_OUT)" --archive "$(CHC_GUARDED_OUT)/report" --workers $(WORKERS)

chc26-guarded-audit:
	$(PYTHON) -m evaluation.chc_guarded_report

chc26-guarded-replay:
	$(PYTHON) -m evaluation.chc_guarded_report --replay --workers $(WORKERS)

CHC_LOCATIONS_OUT ?= build/chc26/locations-rerun
.PHONY: chc26-locations-dev chc26-locations-resume chc26-locations-audit chc26-locations-replay
chc26-locations-resume: LOCATIONS_FLAGS = --resume
chc26-locations-dev chc26-locations-resume:
	$(PYTHON) -m evaluation.chc_locations --output "$(CHC_LOCATIONS_OUT)" --workers $(CHC_DEV_WORKERS) $(LOCATIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_locations_report --from-run "$(CHC_LOCATIONS_OUT)" --archive "$(CHC_LOCATIONS_OUT)/report" --workers $(WORKERS)

chc26-locations-audit:
	$(PYTHON) -m evaluation.chc_locations_report

chc26-locations-replay:
	$(PYTHON) -m evaluation.chc_locations_report --replay --workers $(WORKERS)

CHC_DISJUNCTIONS_OUT ?= build/chc26/disjunctions-rerun
.PHONY: chc26-disjunctions-dev chc26-disjunctions-resume chc26-disjunctions-audit chc26-disjunctions-replay
chc26-disjunctions-resume: DISJUNCTIONS_FLAGS = --resume
chc26-disjunctions-dev chc26-disjunctions-resume:
	$(PYTHON) -m evaluation.chc_disjunctions --output "$(CHC_DISJUNCTIONS_OUT)" --workers $(CHC_DEV_WORKERS) $(DISJUNCTIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_disjunctions_report --from-run "$(CHC_DISJUNCTIONS_OUT)" --archive "$(CHC_DISJUNCTIONS_OUT)/report" --workers $(WORKERS)

chc26-disjunctions-audit:
	$(PYTHON) -m evaluation.chc_disjunctions_report

chc26-disjunctions-replay:
	$(PYTHON) -m evaluation.chc_disjunctions_report --replay --workers $(WORKERS)

CHC_RANKED_OUT ?= build/chc26/ranked-rerun
.PHONY: chc26-ranked-dev chc26-ranked-resume chc26-ranked-audit chc26-ranked-replay
chc26-ranked-resume: RANKED_FLAGS = --resume
chc26-ranked-dev chc26-ranked-resume:
	$(PYTHON) -m evaluation.chc_ranked --output "$(CHC_RANKED_OUT)" --workers $(CHC_DEV_WORKERS) $(RANKED_FLAGS)
	$(PYTHON) -m evaluation.chc_ranked_report --from-run "$(CHC_RANKED_OUT)" --archive "$(CHC_RANKED_OUT)/report" --workers $(WORKERS)

chc26-ranked-audit:
	$(PYTHON) -m evaluation.chc_ranked_report

chc26-ranked-replay:
	$(PYTHON) -m evaluation.chc_ranked_report --replay --workers $(WORKERS)

CHC_STABILITY_OUT ?= build/chc26/stability-rerun
.PHONY: chc26-stability-dev chc26-stability-resume chc26-stability-audit chc26-stability-replay
chc26-stability-resume: STABILITY_FLAGS = --resume
chc26-stability-dev chc26-stability-resume:
	$(PYTHON) -m evaluation.chc_stability --output "$(CHC_STABILITY_OUT)" --workers $(CHC_DEV_WORKERS) $(STABILITY_FLAGS)
	$(PYTHON) -m evaluation.chc_stability_report --from-run "$(CHC_STABILITY_OUT)" --archive "$(CHC_STABILITY_OUT)/report" --workers $(WORKERS)

chc26-stability-audit:
	$(PYTHON) -m evaluation.chc_stability_report

chc26-stability-replay:
	$(PYTHON) -m evaluation.chc_stability_report --replay --workers $(WORKERS)

CHC_STABLE_GAP_OUT ?= build/chc26/stable-gap-rerun
.PHONY: chc26-stable-gap-dev chc26-stable-gap-audit chc26-stable-gap-replay
chc26-stable-gap-dev:
	$(PYTHON) -m evaluation.chc_stable_gap --output "$(CHC_STABLE_GAP_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_stable_choices --output "$(CHC_STABLE_GAP_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_stable_routes --output "$(CHC_STABLE_GAP_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_stable_evidence --output "$(CHC_STABLE_GAP_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.chc_stable_gap_report --from-run "$(CHC_STABLE_GAP_OUT)" --archive "$(CHC_STABLE_GAP_OUT)/report"

chc26-stable-gap-audit:
	$(PYTHON) -m evaluation.chc_stable_gap_report

chc26-stable-gap-replay:
	$(PYTHON) -m evaluation.chc_stable_gap_report --replay --workers $(WORKERS)

CHC_SEPARATORS_OUT ?= build/chc26/separators-rerun
.PHONY: chc26-separators-dev chc26-separators-resume chc26-separators-audit chc26-separators-replay
chc26-separators-resume: SEPARATOR_FLAGS = --resume
chc26-separators-dev chc26-separators-resume:
	$(PYTHON) -m evaluation.chc_separators --output "$(CHC_SEPARATORS_OUT)" --workers $(CHC_DEV_WORKERS) $(SEPARATOR_FLAGS)
	$(PYTHON) -m evaluation.chc_separators_report --from-run "$(CHC_SEPARATORS_OUT)" --archive "$(CHC_SEPARATORS_OUT)/report" --workers $(WORKERS)

chc26-separators-audit:
	$(PYTHON) -m evaluation.chc_separators_report

chc26-separators-replay:
	$(PYTHON) -m evaluation.chc_separators_report --replay --workers $(WORKERS)

CHC_REFINEMENT_OUT ?= build/chc26/refinement-rerun
.PHONY: chc26-refinement-dev chc26-refinement-resume chc26-refinement-audit chc26-refinement-replay
chc26-refinement-resume: REFINEMENT_FLAGS = --resume
chc26-refinement-dev chc26-refinement-resume:
	$(PYTHON) -m evaluation.chc_refinement --output "$(CHC_REFINEMENT_OUT)" --workers $(CHC_DEV_WORKERS) $(REFINEMENT_FLAGS)
	$(PYTHON) -m evaluation.chc_refinement_report --from-run "$(CHC_REFINEMENT_OUT)" --archive "$(CHC_REFINEMENT_OUT)/report" --workers $(WORKERS)

chc26-refinement-audit:
	$(PYTHON) -m evaluation.chc_refinement_report

chc26-refinement-replay:
	$(PYTHON) -m evaluation.chc_refinement_report --replay --workers $(WORKERS)

CHC_REPEAT_OUT ?= build/chc26/refinement-repeat
CHC_REPEAT_PARENT ?= $(CHC_REFINEMENT_OUT)/report
.PHONY: chc26-refinement-repeat chc26-refinement-repeat-audit chc26-refinement-repeat-replay
chc26-refinement-repeat:
	$(PYTHON) -m evaluation.chc_refinement --methods progress-or --output "$(CHC_REPEAT_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_refinement_repeat --from-run "$(CHC_REPEAT_OUT)" --archive "$(CHC_REPEAT_PARENT)" --workers $(WORKERS)

chc26-refinement-repeat-audit:
	$(PYTHON) -m evaluation.chc_refinement_repeat

chc26-refinement-repeat-replay:
	$(PYTHON) -m evaluation.chc_refinement_repeat --replay --workers $(WORKERS)

CHC_RESERVE_OUT ?= build/chc26/reserve-rerun
CHC_RESERVE_WORKERS ?= 12
.PHONY: chc26-reserve-dev chc26-reserve-resume chc26-reserve-audit chc26-reserve-replay
chc26-reserve-resume: RESERVE_FLAGS = --resume
chc26-reserve-dev chc26-reserve-resume:
	$(PYTHON) -m evaluation.chc_reserve --output "$(CHC_RESERVE_OUT)" --workers $(CHC_RESERVE_WORKERS) $(RESERVE_FLAGS)
	$(PYTHON) -m evaluation.chc_reserve_report --from-run "$(CHC_RESERVE_OUT)" --archive "$(CHC_RESERVE_OUT)/report" --workers $(WORKERS)

chc26-reserve-audit:
	$(PYTHON) -m evaluation.chc_reserve_report

chc26-reserve-replay:
	$(PYTHON) -m evaluation.chc_reserve_report --replay --workers $(WORKERS)

CHC_RESERVE_PARENT ?= $(CHC_RESERVE_OUT)/report
.PHONY: chc26-reserve-repeat chc26-reserve-repeat-resume chc26-reserve-repeat-audit chc26-reserve-repeat-replay
chc26-reserve-repeat-resume: RESERVE_REPEAT_FLAGS = --resume
chc26-reserve-repeat chc26-reserve-repeat-resume:
	$(PYTHON) -m evaluation.chc_reserve_repeat --parent "$(CHC_RESERVE_PARENT)" --output "$(CHC_RESERVE_OUT)/repeat" $(RESERVE_REPEAT_FLAGS)
	$(PYTHON) -m evaluation.chc_reserve_report --repeat --from-run "$(CHC_RESERVE_OUT)/repeat" --archive "$(CHC_RESERVE_PARENT)" --workers $(WORKERS)

chc26-reserve-repeat-audit:
	$(PYTHON) -m evaluation.chc_reserve_report --repeat

chc26-reserve-repeat-replay:
	$(PYTHON) -m evaluation.chc_reserve_report --repeat --replay --workers $(WORKERS)

CHC_RESERVE_GAP_OUT ?= build/chc26/reserve-gap-rerun
.PHONY: chc26-reserve-gap-dev chc26-reserve-gap-audit chc26-reserve-gap-replay
chc26-reserve-gap-dev:
	$(PYTHON) -m evaluation.chc_reserve_gap --output "$(CHC_RESERVE_GAP_OUT)" --workers $(CHC_RESERVE_WORKERS)
	$(PYTHON) -m evaluation.chc_reserve_routes --output "$(CHC_RESERVE_GAP_OUT)" --workers $(CHC_RESERVE_WORKERS)
	$(PYTHON) -m evaluation.chc_reserve_evidence --output "$(CHC_RESERVE_GAP_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.chc_reserve_certificates --output "$(CHC_RESERVE_GAP_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.chc_reserve_gap_report --from-run "$(CHC_RESERVE_GAP_OUT)" --archive "$(CHC_RESERVE_GAP_OUT)/report"

chc26-reserve-gap-audit:
	$(PYTHON) -m evaluation.chc_reserve_gap_report

chc26-reserve-gap-replay:
	$(PYTHON) -m evaluation.chc_reserve_gap_report --replay --workers $(WORKERS)

CHC_VIOLATIONS_OUT ?= build/chc26/violations-rerun
.PHONY: chc26-violations-dev chc26-violations-audit chc26-violations-replay
chc26-violations-dev:
	$(PYTHON) -m evaluation.chc_violations --run --archive "$(CHC_VIOLATIONS_OUT)"

chc26-violations-audit:
	$(PYTHON) -m evaluation.chc_violations

chc26-violations-replay:
	$(PYTHON) -m evaluation.chc_violations --replay

CHC_QUERIES_OUT ?= build/chc26/queries-rerun
CHC_QUERIES_WORKERS ?= 8
CHC_QUERIES_PRESSURE ?= 16
.PHONY: chc26-queries-dev chc26-queries-resume chc26-queries-audit chc26-queries-replay
chc26-queries-resume: QUERIES_FLAGS = --resume
chc26-queries-dev chc26-queries-resume:
	$(PYTHON) -m evaluation.chc_queries --output "$(CHC_QUERIES_OUT)" --workers $(CHC_QUERIES_WORKERS) --pressure $(CHC_QUERIES_PRESSURE) $(QUERIES_FLAGS)
	$(PYTHON) -m evaluation.chc_query_study --output "$(CHC_QUERIES_OUT)" $(QUERIES_FLAGS)
	$(PYTHON) -m evaluation.chc_query_report --from-run "$(CHC_QUERIES_OUT)" --archive "$(CHC_QUERIES_OUT)/report" --workers $(WORKERS)

chc26-queries-audit:
	$(PYTHON) -m evaluation.chc_query_report

chc26-queries-replay:
	$(PYTHON) -m evaluation.chc_query_report --workers $(WORKERS)

CHC_STRONG_OUT ?= build/chc26/strong-rerun
CHC_STRONG_WORKERS ?= 16
.PHONY: chc26-strong-setup chc26-strong-smoke chc26-strong-dev chc26-strong-resume chc26-strong-audit chc26-strong-replay
chc26-strong-setup: golem-setup
	$(PYTHON) -m evaluation.chc_strong --install

chc26-strong-smoke: chc26-strong-setup
	$(PYTHON) -m evaluation.chc_strong --smoke --workers 4

chc26-strong-resume: STRONG_FLAGS = --resume
chc26-strong-dev chc26-strong-resume: chc26-strong-setup
	$(PYTHON) -m evaluation.chc_strong --output "$(CHC_STRONG_OUT)" --workers $(CHC_STRONG_WORKERS) $(STRONG_FLAGS)
	$(PYTHON) -m evaluation.chc_strong_diagnosis --output "$(CHC_STRONG_OUT)" $(STRONG_FLAGS)
	$(PYTHON) -m evaluation.chc_strong_report --from-run "$(CHC_STRONG_OUT)" --archive "$(CHC_STRONG_OUT)/report" --workers $(WORKERS)

chc26-strong-audit:
	$(PYTHON) -m evaluation.chc_strong_report

chc26-strong-replay:
	$(PYTHON) -m evaluation.chc_strong_report --workers $(WORKERS)

CHC_PATH_OUT ?= build/chc26/paths-rerun
CHC_PATH_WORKERS ?= 6
.PHONY: chc26-paths-audit chc26-paths-replay chc26-paths-dev
chc26-paths-audit:
	$(PYTHON) -m evaluation.chc_path_report

chc26-paths-replay:
	$(PYTHON) -m evaluation.chc_path_report --workers $(CHC_PATH_WORKERS)

chc26-paths-dev:
	$(PYTHON) -m evaluation.chc_paths --output "$(CHC_PATH_OUT)" --workers $(CHC_PATH_WORKERS)
	$(PYTHON) -m evaluation.chc_path_replay --output "$(CHC_PATH_OUT)" --workers $(CHC_PATH_WORKERS)
	$(PYTHON) -m evaluation.chc_path_report --folder "$(CHC_PATH_OUT)" --write


CHC_STAGE_WORKERS ?= 16
CHC_ZONE_OUT ?= build/chc26/zone-rerun
.PHONY: chc26-zone-dev chc26-zone-replay chc26-zone-audit
chc26-zone-dev:
	$(PYTHON) -m evaluation.chc_stage "$(CHC_ZONE_OUT)" incremental-queries zone-deep --workers $(CHC_STAGE_WORKERS) --resume
	$(PYTHON) -m evaluation.chc_stage_report "$(CHC_ZONE_OUT)" --write
	$(PYTHON) -m evaluation.chc_stage_repeat "$(CHC_ZONE_OUT)" incremental-queries zone-deep --run
chc26-zone-replay: STAGE_REPLAY = --workers $(WORKERS)
chc26-zone-audit chc26-zone-replay:
	$(PYTHON) -m evaluation.chc_stage_report benchmarks/chc26/zone $(STAGE_REPLAY)
	$(PYTHON) -m evaluation.chc_stage_repeat benchmarks/chc26/zone incremental-queries zone-deep $(STAGE_REPLAY)


CHC_LOCAL_OUT ?= build/chc26/local-rerun
CHC_LOCAL_WORKERS ?= 8
CHC_LOCAL_PRESSURE ?= 16
.PHONY: chc26-local-dev chc26-local-resume chc26-local-audit chc26-local-replay
chc26-local-resume: LOCAL_FLAGS = --resume
chc26-local-dev chc26-local-resume:
	$(PYTHON) -m evaluation.chc_local --output "$(CHC_LOCAL_OUT)" --workers $(CHC_LOCAL_WORKERS) --pressure $(CHC_LOCAL_PRESSURE) $(LOCAL_FLAGS)
	$(PYTHON) -m evaluation.chc_local_study --output "$(CHC_LOCAL_OUT)" $(LOCAL_FLAGS)
	$(PYTHON) -m evaluation.chc_local_report --from-run "$(CHC_LOCAL_OUT)" --archive "$(CHC_LOCAL_OUT)/report" --workers $(WORKERS)
	$(PYTHON) -m evaluation.chc_local_cross --parent "$(CHC_LOCAL_OUT)/report" --collect

chc26-local-audit:
	$(PYTHON) -m evaluation.chc_local_report
	$(PYTHON) -m evaluation.chc_local_cross

chc26-local-replay:
	$(PYTHON) -m evaluation.chc_local_report --workers $(WORKERS)
	$(PYTHON) -m evaluation.chc_local_cross --replay

CHC_INCREMENTAL_OUT ?= build/chc26/incremental-rerun
CHC_INCREMENTAL_WORKERS ?= 8
CHC_INCREMENTAL_PRESSURE ?= 16
.PHONY: chc26-incremental-dev chc26-incremental-resume chc26-incremental-audit chc26-incremental-replay
chc26-incremental-resume: INCREMENTAL_FLAGS = --resume
chc26-incremental-dev chc26-incremental-resume:
	$(PYTHON) -m evaluation.chc_incremental --output "$(CHC_INCREMENTAL_OUT)" --workers $(CHC_INCREMENTAL_WORKERS) --pressure $(CHC_INCREMENTAL_PRESSURE) $(INCREMENTAL_FLAGS)
	$(PYTHON) -m evaluation.chc_mask_study --output "$(CHC_INCREMENTAL_OUT)" $(INCREMENTAL_FLAGS)
	$(PYTHON) -m evaluation.chc_incremental_report --from-run "$(CHC_INCREMENTAL_OUT)" --archive "$(CHC_INCREMENTAL_OUT)/report" --workers $(WORKERS)

chc26-incremental-audit:
	$(PYTHON) -m evaluation.chc_incremental_report

chc26-incremental-replay:
	$(PYTHON) -m evaluation.chc_incremental_report --workers $(WORKERS)

CHC_REGIONS_OUT ?= build/chc26/regions-rerun
CHC_REGIONS_WORKERS ?= 8
CHC_REGIONS_PRESSURE ?= 16
.PHONY: chc26-regions-dev chc26-regions-resume chc26-regions-audit chc26-regions-replay
chc26-regions-resume: REGIONS_FLAGS = --resume
chc26-regions-dev chc26-regions-resume:
	$(PYTHON) -m evaluation.chc_regions --output "$(CHC_REGIONS_OUT)" --workers $(CHC_REGIONS_WORKERS) --pressure $(CHC_REGIONS_PRESSURE) $(REGIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_hola31 --output "$(CHC_REGIONS_OUT)" $(REGIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_hola_depth --output "$(CHC_REGIONS_OUT)" $(REGIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_region_equivalence --output "$(CHC_REGIONS_OUT)" $(REGIONS_FLAGS)
	$(PYTHON) -m evaluation.chc_regions_report --from-run "$(CHC_REGIONS_OUT)" --archive "$(CHC_REGIONS_OUT)/report" --workers $(WORKERS)

chc26-regions-audit:
	$(PYTHON) -m evaluation.chc_regions_report

chc26-regions-replay:
	$(PYTHON) -m evaluation.chc_regions_report --workers $(WORKERS)

CHC_CACHED_OUT ?= build/chc26/cached-rerun
CHC_CACHED_WORKERS ?= 8
CHC_CACHED_PRESSURE ?= 16
.PHONY: chc26-cached-dev chc26-cached-resume chc26-cached-audit chc26-cached-replay
chc26-cached-resume: CACHED_FLAGS = --resume
chc26-cached-dev chc26-cached-resume:
	$(PYTHON) -m evaluation.chc_cached --output "$(CHC_CACHED_OUT)" --workers $(CHC_CACHED_WORKERS) --pressure $(CHC_CACHED_PRESSURE) $(CACHED_FLAGS)
	$(PYTHON) -m evaluation.chc_cached_report --from-run "$(CHC_CACHED_OUT)" --archive "$(CHC_CACHED_OUT)/report" --workers $(WORKERS)

chc26-cached-audit:
	$(PYTHON) -m evaluation.chc_cached_report

chc26-cached-replay:
	$(PYTHON) -m evaluation.chc_cached_report --workers $(WORKERS)

CHC_NETBSD_OUT ?= build/chc26/netbsd-rerun
CHC_NETBSD_SLOTS ?= 8
CHC_NETBSD_LOAD ?= 16
.PHONY: chc26-netbsd-dev chc26-netbsd-audit chc26-netbsd-replay
chc26-netbsd-dev:
	$(PYTHON) -m evaluation.chc_netbsd --workers $(CHC_NETBSD_SLOTS) --output "$(CHC_NETBSD_OUT)"
	$(PYTHON) -m evaluation.chc_netbsd --workers $(CHC_NETBSD_LOAD) --output "$(CHC_NETBSD_OUT)/loaded"
	$(PYTHON) -m evaluation.chc_netbsd_report --from-run "$(CHC_NETBSD_OUT)" --archive "$(CHC_NETBSD_OUT)/report" --replay

chc26-netbsd-audit:
	$(PYTHON) -m evaluation.chc_netbsd_report

chc26-netbsd-replay:
	$(PYTHON) -m evaluation.chc_netbsd_report --replay

CHC_ELASTIC_OUT ?= build/chc26/elastic-rerun
CHC_ELASTIC_WORKERS ?= 8
.PHONY: chc26-elastic-dev chc26-elastic-resume chc26-elastic-audit chc26-elastic-replay
chc26-elastic-resume: ELASTIC_FLAGS = --resume
chc26-elastic-dev chc26-elastic-resume:
	$(PYTHON) -m evaluation.chc_elastic --output "$(CHC_ELASTIC_OUT)" --workers $(CHC_ELASTIC_WORKERS) $(ELASTIC_FLAGS)
	$(PYTHON) -m evaluation.chc_elastic_slots --output "$(CHC_ELASTIC_OUT)" $(ELASTIC_FLAGS)

	$(PYTHON) -m evaluation.chc_elastic_report --from-run "$(CHC_ELASTIC_OUT)" --archive "$(CHC_ELASTIC_OUT)/report" --workers $(WORKERS)

chc26-elastic-audit:
	$(PYTHON) -m evaluation.chc_elastic_report

chc26-elastic-replay:
	$(PYTHON) -m evaluation.chc_elastic_report --workers $(WORKERS)

CHC_TRACE_OUT ?= build/chc26/search-traces-rerun
.PHONY: chc26-search-traces-dev chc26-search-traces-audit chc26-search-traces-replay
chc26-search-traces-dev:
	$(PYTHON) -m evaluation.chc_search_traces --output "$(CHC_TRACE_OUT)"
	$(PYTHON) -m evaluation.chc_search_controls --output "$(CHC_TRACE_OUT)"
	$(PYTHON) -m evaluation.chc_search_frontier --output "$(CHC_TRACE_OUT)"
	$(PYTHON) -m evaluation.chc_search_report --from-run "$(CHC_TRACE_OUT)" --archive "$(CHC_TRACE_OUT)/report" --replay

chc26-search-traces-audit:
	$(PYTHON) -m evaluation.chc_search_report

chc26-search-traces-replay:
	$(PYTHON) -m evaluation.chc_search_report --replay

CHC_SHARED_OUT ?= build/chc26/shared-budget-rerun
CHC_SHARED_WORKERS ?= 8
.PHONY: chc26-shared-budget-dev chc26-shared-budget-resume chc26-shared-budget-audit chc26-shared-budget-replay
chc26-shared-budget-resume: SHARED_FLAGS = --resume
chc26-shared-budget-dev chc26-shared-budget-resume:
	$(PYTHON) -m evaluation.chc_shared_budget --output "$(CHC_SHARED_OUT)" --workers $(CHC_SHARED_WORKERS) $(SHARED_FLAGS)
	$(PYTHON) -m evaluation.chc_shared_budget_report --from-run "$(CHC_SHARED_OUT)" --archive "$(CHC_SHARED_OUT)/report" --workers $(WORKERS)

chc26-shared-budget-audit:
	$(PYTHON) -m evaluation.chc_shared_budget_report

chc26-shared-budget-replay:
	$(PYTHON) -m evaluation.chc_shared_budget_report --replay --workers $(WORKERS)

CHC_PREFIX_OUT ?= build/chc26/prefix-budget-rerun
CHC_PREFIX_WORKERS ?= 8
.PHONY: chc26-prefix-budget-dev chc26-prefix-budget-resume chc26-prefix-budget-audit chc26-prefix-budget-replay
chc26-prefix-budget-resume: PREFIX_FLAGS = --resume
chc26-prefix-budget-dev chc26-prefix-budget-resume:
	$(PYTHON) -m evaluation.chc_prefix_budget --output "$(CHC_PREFIX_OUT)" --workers $(CHC_PREFIX_WORKERS) $(PREFIX_FLAGS)
	$(PYTHON) -m evaluation.chc_prefix_budget_report --from-run "$(CHC_PREFIX_OUT)" --archive "$(CHC_PREFIX_OUT)/report" --workers $(WORKERS)

chc26-prefix-budget-audit:
	$(PYTHON) -m evaluation.chc_prefix_budget_report

chc26-prefix-budget-replay:
	$(PYTHON) -m evaluation.chc_prefix_budget_report --replay --workers $(WORKERS)

CHC_RELATION_CERT_OUT ?= build/chc26/relation-cert-rerun
.PHONY: chc26-relation-cert-dev chc26-relation-cert-resume chc26-relation-cert-audit chc26-relation-cert-replay chc26-relation-cert-export
chc26-relation-cert-resume: RELATION_CERT_FLAGS = --resume
chc26-relation-cert-dev chc26-relation-cert-resume:
	$(PYTHON) -m evaluation.chc_relation_cert --output "$(CHC_RELATION_CERT_OUT)" --workers $(CHC_RESERVE_WORKERS) $(RELATION_CERT_FLAGS)
	$(PYTHON) -m evaluation.chc_relation_cert_report --from-run "$(CHC_RELATION_CERT_OUT)" --archive "$(CHC_RELATION_CERT_OUT)/report" --workers $(WORKERS)

chc26-relation-cert-audit:
	$(PYTHON) -m evaluation.chc_relation_cert_report

chc26-relation-cert-export:
	$(PYTHON) -m evaluation.chc_relation_cert_export | cmp - benchmarks/chc26/relation-cert/export.csv

chc26-relation-cert-replay:
	$(PYTHON) -m evaluation.chc_relation_cert_report --replay --workers $(WORKERS)

CHC_RESIDUAL_OUT ?= build/chc26/residual-rerun
.PHONY: chc26-residual-dev chc26-residual-audit chc26-residual-replay
chc26-residual-dev:
	$(PYTHON) -m evaluation.chc_residual --output "$(CHC_RESIDUAL_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_residual_limits --output "$(CHC_RESIDUAL_OUT)" --workers $(CHC_DEV_WORKERS)
	$(PYTHON) -m evaluation.chc_residual_pairs --output "$(CHC_RESIDUAL_OUT)"
	$(PYTHON) -m evaluation.chc_residual_report --from-run "$(CHC_RESIDUAL_OUT)" --archive "$(CHC_RESIDUAL_OUT)/report" --workers $(WORKERS)

chc26-residual-audit:
	$(PYTHON) -m evaluation.chc_residual_report

chc26-residual-replay:
	$(PYTHON) -m evaluation.chc_residual_report --replay --workers $(WORKERS)

.PHONY: bench-heldout bench-heldout-audit
bench-heldout: golem-setup
	$(PYTHON) -m evaluation.heldout --output-dir "$(HELDOUT_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.heldout_ice --output-dir "$(HELDOUT_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.heldout_report --results "$(HELDOUT_OUT)" --include-time-only

bench-heldout-audit:
	$(PYTHON) -m evaluation.heldout_report --results benchmarks/heldout --output-dir build/heldout/recheck --include-time-only
	@set -e; for file in RESULTS.md decisions.csv audit.json; do \
		cmp "benchmarks/heldout/$$file" "build/heldout/recheck/$$file"; \
	done

.PHONY: bench-generalization bench-generalization-audit
bench-generalization: golem-setup
	$(PYTHON) -m evaluation.replay --output-dir "$(GENERALIZATION_OUT)" --workers $(WORKERS)
	$(PYTHON) -m evaluation.replay --output-dir "$(GENERALIZATION_OUT)" --workers $(WORKERS) --time-only
	$(PYTHON) -m evaluation.report --results "$(GENERALIZATION_OUT)" --include-time-only --output-dir "$(GENERALIZATION_OUT)"

bench-generalization-audit:
	$(PYTHON) -m evaluation.report --results benchmarks/generalization --include-time-only --output-dir build/generalization/recheck
	@set -e; for file in comparison.md ABLATION.md decisions.csv variants.json audit.json; do \
		cmp "benchmarks/generalization/$$file" "build/generalization/recheck/$$file"; \
	done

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

.PHONY: bench-m42bc bench-m42bc-scale bench-m42bc-repeat bench-m42bc-audit

bench-m42bc:
	$(PYTHON) -m loopinv.m42bc --workers $(WORKERS) --output-dir "$(M42BC_OUT)"
	$(PYTHON) -m loopinv.m42bc_report --results "$(M42BC_OUT)" --output-dir "$(M42BC_OUT)"

bench-m42bc-scale:
	$(PYTHON) -m loopinv.m42bc --scale --workers $(WORKERS) --output-dir "$(M42BC_OUT)"
	$(PYTHON) -m loopinv.m42bc_report --scale --results "$(M42BC_OUT)" --output-dir "$(M42BC_OUT)"

bench-m42bc-repeat:
	$(PYTHON) -m loopinv.m42bc_repeat --results "$(M42BC_OUT)"

bench-m42bc-audit:
	$(PYTHON) -m loopinv.m42bc_report --results "$(M42BC_OUT)" --output-dir build/m42bc/recheck
	$(PYTHON) -m loopinv.m42bc_report --scale --results "$(M42BC_OUT)" --output-dir build/m42bc/recheck
	$(if $(wildcard $(M42BC_OUT)/serial/config.json),$(PYTHON) -m loopinv.m42bc_repeat --results "$(M42BC_OUT)" --audit-only)

.PHONY: bench-m43 bench-m43-scale bench-m43-repeat bench-m43-scale-repeat bench-m43-audit

bench-m43: SUITE = dev
bench-m43-scale: SUITE = scale
bench-m43-repeat: SUITE = serial
bench-m43-scale-repeat: SUITE = scale-serial
bench-m43 bench-m43-scale bench-m43-repeat bench-m43-scale-repeat:
	$(PYTHON) -m loopinv.m43 --suite $(SUITE) --workers $(WORKERS) --output-dir "$(M43_OUT)"
	$(PYTHON) -m loopinv.m43_report --suite $(SUITE) --results "$(M43_OUT)" --output-dir "$(M43_OUT)"

bench-m43-audit:
	$(PYTHON) -m loopinv.m43_report --suite dev --results "$(M43_OUT)" --output-dir build/m43/recheck
	$(PYTHON) -m loopinv.m43_report --suite scale --results "$(M43_OUT)" --output-dir build/m43/recheck
	$(if $(wildcard $(M43_OUT)/serial/config.json),$(PYTHON) -m loopinv.m43_report --suite serial --results "$(M43_OUT)" --output-dir build/m43/recheck)
	$(if $(wildcard $(M43_OUT)/scale-serial/config.json),$(PYTHON) -m loopinv.m43_report --suite scale-serial --results "$(M43_OUT)" --output-dir build/m43/recheck)

.PHONY: bench-m44 bench-m44-scale bench-m44-repeat bench-m44-scale-repeat bench-m44-audit

bench-m44: SUITE = dev
bench-m44-scale: SUITE = scale
bench-m44-repeat: SUITE = serial
bench-m44-scale-repeat: SUITE = scale-serial
bench-m44 bench-m44-scale bench-m44-repeat bench-m44-scale-repeat:
	$(PYTHON) -m loopinv.m44 --suite $(SUITE) $(M44_FLAGS) --workers $(WORKERS) --output-dir "$(M44_OUT)"
	$(PYTHON) -m loopinv.m44_report --suite $(SUITE) $(M44_FLAGS) --results "$(M44_OUT)" --output-dir "$(M44_OUT)"

bench-m44-audit:
	$(PYTHON) -m loopinv.m44_report --suite dev $(M44_FLAGS) --results "$(M44_OUT)" --output-dir build/m44/recheck
	$(PYTHON) -m loopinv.m44_report --suite scale $(M44_FLAGS) --results "$(M44_OUT)" --output-dir build/m44/recheck
	$(if $(wildcard $(M44_OUT)$(M44_SUBDIR)/serial/config.json),$(PYTHON) -m loopinv.m44_report --suite serial $(M44_FLAGS) --results "$(M44_OUT)" --output-dir build/m44/recheck)
	$(if $(wildcard $(M44_OUT)$(M44_SUBDIR)/scale-serial/config.json),$(PYTHON) -m loopinv.m44_report --suite scale-serial $(M44_FLAGS) --results "$(M44_OUT)" --output-dir build/m44/recheck)

.PHONY: modular-manifest bench-m5 bench-m5-modular bench-m5-repeat bench-m5-modular-repeat bench-m5-audit

modular-manifest:
	$(PYTHON) -m loopinv.synthetic_modular --output build/m5/synthetic-modular.json
	cmp benchmarks/m5/synthetic-modular.json build/m5/synthetic-modular.json

bench-m5: SUITE = dev
bench-m5-modular: SUITE = modular
bench-m5-repeat: SUITE = serial
bench-m5-modular-repeat: SUITE = modular-serial
bench-m5 bench-m5-modular bench-m5-repeat bench-m5-modular-repeat:
	$(PYTHON) -m loopinv.m5 --suite $(SUITE) $(M5_FLAGS) --workers $(WORKERS) --output-dir "$(M5_OUT)"
	$(PYTHON) -m loopinv.m5_report --suite $(SUITE) $(M5_FLAGS) --results "$(M5_OUT)" --output-dir "$(M5_OUT)"

bench-m5-audit: modular-manifest
	$(PYTHON) -m loopinv.m5_report --suite dev $(M5_FLAGS) --results "$(M5_OUT)" --output-dir build/m5/recheck
	$(PYTHON) -m loopinv.m5_report --suite modular $(M5_FLAGS) --results "$(M5_OUT)" --output-dir build/m5/recheck
	$(if $(wildcard $(M5_OUT)$(M5_SUBDIR)/serial/config.json),$(PYTHON) -m loopinv.m5_report --suite serial $(M5_FLAGS) --results "$(M5_OUT)" --output-dir build/m5/recheck)
	$(if $(wildcard $(M5_OUT)$(M5_SUBDIR)/modular-serial/config.json),$(PYTHON) -m loopinv.m5_report --suite modular-serial $(M5_FLAGS) --results "$(M5_OUT)" --output-dir build/m5/recheck)

.PHONY: bench-m6 bench-m6-modular bench-m6-scale bench-m6-repeat bench-m6-modular-repeat bench-m6-scale-repeat bench-m6-audit
bench-m6: SUITE = dev
bench-m6-modular: SUITE = modular
bench-m6-scale: SUITE = scale
bench-m6-repeat: SUITE = serial
bench-m6-modular-repeat: SUITE = modular-serial
bench-m6-scale-repeat: SUITE = scale-serial
bench-m6 bench-m6-modular bench-m6-scale bench-m6-repeat bench-m6-modular-repeat bench-m6-scale-repeat:
	$(PYTHON) -m loopinv.m6 --suite $(SUITE) --workers $(WORKERS) --output-dir "$(M6_OUT)"
	$(PYTHON) -m loopinv.m6_report --suite $(SUITE) --results "$(M6_OUT)" --output-dir "$(M6_OUT)"

bench-m6-audit: modular-manifest
	@set -e; for suite in dev modular scale serial modular-serial scale-serial; do \
		$(PYTHON) -m loopinv.m6_report --suite "$$suite" --results "$(M6_OUT)" --output-dir build/m6/recheck; \
	done

.PHONY: bench-m63 bench-m63-modular bench-m63-scale bench-m63-parallel bench-m63-serial bench-m63-audit
bench-m63: SUITE = dev
bench-m63-modular: SUITE = modular
bench-m63-scale: SUITE = scale
bench-m63-parallel: SUITE = parallel
bench-m63-serial: SUITE = serial
bench-m63 bench-m63-modular bench-m63-scale bench-m63-parallel bench-m63-serial:
	$(PYTHON) -m loopinv.m63 --suite $(SUITE) --workers $(WORKERS) --output-dir "$(M63_OUT)"
	$(PYTHON) -m loopinv.m63_report --suite $(SUITE) --results "$(M63_OUT)" --output-dir "$(M63_OUT)"

bench-m63-audit: modular-manifest
	@set -e; for suite in dev modular scale parallel serial; do \
		$(PYTHON) -m loopinv.m63_report --suite "$$suite" --results "$(M63_OUT)" --output-dir build/m63/recheck; \
	done
