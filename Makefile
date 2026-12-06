.PHONY: setup check fix qdrant-up qdrant-down reproduce clean-data

QDRANT_READY_URL := http://127.0.0.1:6333/readyz

# Install every dependency group from the lock file, then the git hooks.
setup:
	uv sync --locked --all-groups
	uv run --locked pre-commit install

# Lint, format check, types, import rules and tests. CI runs this target.
# A loop states its stop condition in its header, so while True is refused.
check:
	@if grep -rnE --include='*.py' '^[[:space:]]*while[[:space:]]+True[[:space:]]*:' src tests; then \
		echo "Write the loop's stop condition in its header, not while True." >&2; exit 1; \
	fi
	uv run --locked ruff check
	uv run --locked ruff format --check
	uv run --locked mypy
	uv run --locked lint-imports
	uv run --locked pytest --cov=hangar --cov-report=term-missing

# Format the code, then apply ruff's safe fixes.
fix:
	uv run --locked ruff format
	uv run --locked ruff check --fix

# Start Qdrant and wait up to 30 seconds until it is ready.
qdrant-up:
	docker compose up -d qdrant
	@for i in $$(seq 30); do \
		curl -sf $(QDRANT_READY_URL) > /dev/null && echo "Qdrant is ready." && exit 0; \
		sleep 1; \
	done; \
	echo "Qdrant did not become ready in 30 seconds." >&2; exit 1

qdrant-down:
	docker compose down

# Rebuild everything from a clean clone, then answer the seed set again.
# dvc repro skips the seed run while its committed outputs are up to date,
# so the second command forces that stage alone (-s keeps -f from forcing
# the stages before it). When results/ holds a sheet scored by hand, the
# run keeps its files in data/runs/ and leaves the committed results alone.
reproduce: setup qdrant-up
	uv run --locked dvc repro
	uv run --locked dvc repro -f -s seed-run

# Delete downloaded documents, pipeline outputs and the Qdrant volume.
clean-data:
	@printf "Delete data/ and the Qdrant volume? [y/N] "; \
	read -r answer; \
	if [ "$$answer" = "y" ] || [ "$$answer" = "Y" ]; then \
		rm -rf data; \
		docker compose down -v; \
		echo "Deleted data/ and the Qdrant volume."; \
	else \
		echo "Nothing deleted."; \
	fi
