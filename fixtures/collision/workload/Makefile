# The workload of ci/collision.sh (docs/adr/0151): `gates` is the judge both
# the stub ci step and the real main check (core/mainline.py) call.
GATES ?= sast test
GATES_OUT ?= .gates-out
.PHONY: gates
gates: ; @sh gates/run.sh "$(BASE)" "$(HEAD)" "$(GATES)" "$(GATES_OUT)"
