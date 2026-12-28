PY := PYTHONPATH=src python3

.PHONY: help refresh reuse verify kpi bench test clean
help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

refresh: ## land the window, rebuild every layer, write reports/nyc311-weekly.xlsx
	$(PY) -m nyc311 refresh

reuse: ## rebuild from the last landing instead of downloading again
	$(PY) -m nyc311 refresh --reuse

verify: ## check the eight invariants, exit non-zero if one fails
	$(PY) -m nyc311 verify

kpi: ## print the KPI sheet as JSON
	$(PY) -m nyc311 kpi

bench: ## percentile latency of the KPI and reconciliation statements
	$(PY) -m nyc311 bench --iterations 25

test: ## run the test suite
	$(PY) -m pytest tests -q

clean: ## remove the local database and the workbook
	rm -f data/*.sqlite data/*.sqlite-wal data/*.sqlite-shm data/refresh.lock reports/*.xlsx
