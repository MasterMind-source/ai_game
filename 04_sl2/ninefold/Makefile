# Ninefold Echoes 构建入口
DOTNET_ROOT ?= /home/master/data/workspace/infra/toolchains/dotnet/9.0
DOTNET ?= $(DOTNET_ROOT)/dotnet
DIST := dist/ninefold
TEST_PORT ?= 18775

export DOTNET_ROOT
export DOTNET_ROLL_FORWARD := LatestMajor

.PHONY: deps core sim dist run serve test clean

deps:
	$(DOTNET) restore src/Core/sts2.csproj
	$(DOTNET) restore src/mods/ninefold.sim/Ninefold.Sim.csproj

core:
	$(DOTNET) build -c Release src/Core/sts2.csproj

sim:
	$(DOTNET) build -c Release src/mods/ninefold.sim/Ninefold.Sim.csproj
	cp src/mods/ninefold.sim/bin/Release/ninefold.sim.dll $(DIST)/mods/ninefold.sim/
	cp src/mods/ninefold.sim/ninefold.sim.json src/mods/ninefold.sim/arena_shell.tscn \
		src/mods/ninefold.sim/arena_lobby.tscn src/mods/ninefold.sim/arena_lobby.gd $(DIST)/mods/ninefold.sim/

	# Vocabulary is embedded: loose JSON below mods is scanned as a mod manifest.
	rm -f $(DIST)/mods/ninefold.sim/vocab/vocab.json $(DIST)/mods/ninefold.sim/vocab/catalog.json \
		$(DIST)/mods/ninefold.sim/vocab/fair-localization-eng.json $(DIST)/mods/ninefold.sim/vocab/removal-ratings.json
	cp src/mods/ninefold.sim/spire/THIRD_PARTY_NOTICES.md $(DIST)/mods/ninefold.sim/

dist: sim
	cd $(DIST) && ./tools/relink.sh

run:
	cd $(DIST) && ./run.sh

serve:
	cd $(DIST) && ./run-headless.sh

test:
	@set -eu; \
	cd $(DIST); \
	test_dir=$$(mktemp -d "$${TMPDIR:-/tmp}/ninefold-test.XXXXXX"); \
	log="$$test_dir/host.log"; \
	cp -R userdata.default "$$test_dir/userdata"; \
	NINEFOLD_PORT=$(TEST_PORT) NINEFOLD_DATA_HOME="$$test_dir/userdata" \
		NINEFOLD_SEED=FLOWTEST NINEFOLD_CHARACTER=IRONCLAD NINEFOLD_ACT=0 \
		NINEFOLD_ROOM=Monster NINEFOLD_ASCENSION=0 NINEFOLD_AUTOSTART=0 \
		./run-headless.sh >"$$log" 2>&1 & \
	host=$$!; \
	trap 'status=$$?; if kill -0 "$$host" 2>/dev/null; then \
		kill "$$host" 2>/dev/null || :; \
		for attempt in 1 2 3 4 5; do kill -0 "$$host" 2>/dev/null || break; sleep 1; done; \
		kill -KILL "$$host" 2>/dev/null || :; \
		wait "$$host" 2>/dev/null || :; \
	fi; if [ "$$status" -ne 0 ]; then tail -n 60 "$$log"; fi; \
	rm -rf "$$test_dir/userdata"; echo "headless log: $$log"; exit "$$status"' EXIT; \
	trap 'exit 130' INT; trap 'exit 143' TERM; \
	export NINEFOLD_TEST_PID="$$host"; \
	python3 -u tools/flowtest.py $(TEST_PORT); \
	python3 tools/flowtest.py $(TEST_PORT) quit; \
	for attempt in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$$host" 2>/dev/null || break; sleep 1; done; \
	if kill -0 "$$host" 2>/dev/null; then echo "headless did not quit" >&2; exit 1; fi; \
	wait "$$host"; \
	if rg -n '\[ERROR\]|[Ss]egmentation fault' "$$log"; then exit 1; fi

clean:
	rm -rf src/mods/ninefold.sim/bin src/mods/ninefold.sim/obj src/Core/bin src/Core/obj
