# `make check` runs the lint, model and RTL tests locally. It needs Python, uv and Icarus Verilog.
# On GitHub, .github/workflows/test.yaml runs the RTL tests and gds.yaml hardens and checks the chip.

.DEFAULT_GOAL := check
export UV_PROJECT_ENVIRONMENT := $(CURDIR)/.venv
.PHONY: check fix lint test rtl gl synth blind

check: lint test rtl ## Lint, typecheck, model tests, and RTL tests in lockstep with the model.

lint: ## Lint, format check, and typecheck the Python, lint the Verilog.
	uv sync --locked
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	$(if $(shell command -v verilator),verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL --top-module tt_um_dijonkitchen_mimic src/*.v)

test: ## Assembler, model, and every scenario on the golden model.
	uv sync --locked
	uv run pytest

rtl: ## Every scenario on the RTL (Icarus Verilog), each output compared with the model every cycle.
	uv sync --locked
	. .venv/bin/activate && $(MAKE) -C test -s clean && $(MAKE) -C test -s
	uv run python -m cocotb_tools.check_results test/results.xml

gl: ## Every scenario on the gate-level netlist (copy it to test/gate_level_netlist.v, set PDK_ROOT), in lockstep with the model.
	. .venv/bin/activate && $(MAKE) -C test -s clean && $(MAKE) -C test -s GATES=yes
	uv run python -m cocotb_tools.check_results test/results.xml

blind: ## The blind test: five protocols written from the docs alone, graded on the golden model.
	uv sync --locked
	for p in onewire can i2s swd wiegand; do uv run python blind_test/grade/run.py $$p | tail -1; done

fix: ## Apply lint and format fixes.
	uv run ruff check --fix .
	uv run ruff format .
