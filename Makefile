PY ?= python3

.PHONY: setup run test eval eval-offline mcp deploy teardown

setup:              ## create a virtual environment and install requirements.txt
	$(PY) -m venv .venv && .venv/bin/python -m pip install -r requirements.txt

run:                ## start the web app on http://localhost:8000
	$(PY) -m cartpilot.server

test:               ## unit + integration tests (no cloud calls)
	$(PY) -W ignore -m unittest discover -s tests -t . -v

eval:               ## capstone evaluation with the configured LLM -> reports/EVAL_REPORT.md
	$(PY) -m eval.run_eval

eval-offline:       ## evaluation in deterministic mode (zero cost)
	$(PY) -m eval.run_eval --offline

mcp:                ## MCP server over stdio (VS Code / Claude Desktop / MCP Inspector)
	$(PY) -m cartpilot.mcp_stdio --persona cust_priya

deploy:             ## deploy to Azure (see infra/deploy.sh)
	./infra/deploy.sh

teardown:           ## delete the Azure resource group (asks for confirmation)
	./infra/teardown.sh
