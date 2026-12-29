PY      ?= python3
RELINK  ?= ../MHGUXX-Relink
PORTS   ?= ../MHGUXX-Monster-Ports
TMPDIR  ?= $(CURDIR)/.work/tmp
PORTS_ARG = $(if $(wildcard $(PORTS)/tools/registry.py),--ports "$(PORTS)",)
export TMPDIR

.PHONY: test doctor api ports-info ports-list clean

test:
	@mkdir -p "$(TMPDIR)"
	$(PY) -m unittest discover -s tests -v

doctor:
	@mkdir -p "$(TMPDIR)"
	$(PY) -m rmtool doctor --relink "$(RELINK)" $(PORTS_ARG)

api:
	@mkdir -p "$(TMPDIR)"
	$(PY) -m rmtool api $(ARGS) --relink "$(RELINK)"

ports-info:
	@mkdir -p "$(TMPDIR)"
	$(PY) -m rmtool --ports "$(PORTS)" ports info

ports-list:
	@mkdir -p "$(TMPDIR)"
	$(PY) -m rmtool --ports "$(PORTS)" ports list

clean:
	rm -rf .work
