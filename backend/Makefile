.PHONY: install lint typecheck test migrate run
install:
	python -m pip install -e ".[dev]"
lint:
	python -m ruff check .
typecheck:
	python -m mypy src
test:
	python -m pytest
migrate:
	python -m alembic upgrade head
run:
	python -m drop_viewer.main
