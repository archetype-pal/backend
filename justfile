set export

# Compose only auto-loads `.env` from the project root, but this project keeps
# its environment under config/ (README: copy config/test.env -> config/.env).
# Every invocation must therefore name its env file explicitly — omitting it
# makes compose interpolate blanks, and postgres dies with an opaque
# `mkdir: cannot create directory ''`.
compose := "docker compose --env-file config/.env"
compose_test := "docker compose --env-file config/test.env"

# Fail with an actionable message rather than letting compose expand blanks.
_require-env:
    @test -f config/.env || { \
        echo "error: config/.env is missing. Create it from the template:"; \
        echo "    cp config/test.env config/.env"; \
        exit 1; }

# PostgreSQL 19 has a volume of its own. Starting anything before the old data is copied into it
# would create it empty.
_postgres-ready:
    @project="${COMPOSE_PROJECT_NAME:-archetype-dev}"; \
    if docker volume inspect "${project}_postgres18" >/dev/null 2>&1 && ! docker volume inspect "${project}_postgres19" >/dev/null 2>&1; then \
        echo "error: the dev stack now runs PostgreSQL 19, and your data is still in 18. Copy it once:"; \
        echo "    just postgres-upgrade-18-to-19"; \
        exit 1; fi

_default:
    @just --list

build: _require-env
    {{compose}} build

up: _postgres-ready _require-env
    {{compose}} up

down:
    {{compose}} down --remove-orphans

# bg stands for background
up-bg: _postgres-ready _require-env
    {{compose}} up -d

makemigrations: _postgres-ready
    {{compose}} run --rm api python manage.py makemigrations

postgres-version:
    {{compose}} exec -T postgres bash -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SHOW server_version;"'

psql:
    {{compose}} exec postgres bash -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

# Dump the local DB to a timestamped plain-SQL file under backups/ (gitignored via *.sql).
postgres-dump:
    mkdir -p backups
    {{compose}} exec -T postgres bash -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "backups/$(date +%Y%m%d-%H%M%S).sql"

# Destructive: atomically overwrite the local DB from FILE, then resync sequences.
postgres-restore FILE: && sync-sequences
    {{compose}} exec -T postgres bash -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 --single-transaction -c "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;" -f -' < "$FILE"

# Copy the local PostgreSQL 18 data into PostgreSQL 19, once
postgres-upgrade-18-to-19: _require-env
    ./scripts/upgrade-postgres-18-to-19.sh

# Resync every postgres sequence in the public schema to MAX(id) of its owning
# column. Idempotent. Fixes UniqueViolation after explicit-id imports/restores
# when a sequence drifts below MAX(id). Handles both serial and identity
# sequences.
sync-sequences: _postgres-ready
    #!/usr/bin/env bash
    set -euo pipefail
    {{compose}} run --rm api python - <<'PY'
    import os

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    import django
    from django.db import connection

    django.setup()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            DO $$
            DECLARE r record; mv bigint; has_rows boolean;
            BEGIN
              FOR r IN
                SELECT n.nspname AS schema_name, c.relname AS seq, t.relname AS tbl, a.attname AS col
                FROM pg_class c
                JOIN pg_depend d ON d.objid = c.oid AND d.deptype IN ('a', 'i')
                JOIN pg_class t ON d.refobjid = t.oid
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relkind = 'S' AND n.nspname = 'public'
              LOOP
                EXECUTE format(
                  'SELECT COALESCE(MAX(%I), 1), MAX(%I) IS NOT NULL FROM %I.%I',
                  r.col, r.col, r.schema_name, r.tbl
                ) INTO mv, has_rows;
                PERFORM setval(format('%I.%I', r.schema_name, r.seq)::regclass, mv, has_rows);
              END LOOP;
            END $$;
            """
        )
    print(f"Synchronized public id sequences for database {connection.settings_dict['NAME']}.")
    PY

migrate: sync-sequences
    {{compose}} run --rm api python manage.py migrate

restart-api:
    {{compose}} restart api

pytest: _postgres-ready
    {{compose_test}} run --rm api python -m pytest -n auto

pytest-focused: _postgres-ready
    mkdir -p .test-results && chmod 777 .test-results
    {{compose_test}} run --rm -e USE_SQLITE_FOR_TESTS=1 api python -m pytest apps/annotations/tests/tests.py apps/search/tests/test_services.py -q --junitxml=/app/.test-results/junit-focused.xml

pytest-search: _postgres-ready
    {{compose_test}} run --rm api python -m pytest apps/search/tests/ -v

coverage: _postgres-ready
    mkdir -p .test-results && chmod 777 .test-results
    {{compose_test}} run --rm -e COVERAGE_FILE=/tmp/.coverage api python -m pytest -n auto --cov=apps --cov=config --cov-report=term-missing --cov-report=xml:/app/.test-results/coverage.xml --cov-fail-under=55 --junitxml=/app/.test-results/junit.xml

shell: _postgres-ready
    {{compose}} run --rm api python manage.py shell_plus

bash: _postgres-ready
    {{compose}} run --rm api bash

# Meilisearch: create indexes and apply their settings, without documents (run after first deploy or on index_not_found; then sync-all-search-indexes)
setup-search-indexes: _postgres-ready
    {{compose}} run --rm api python manage.py setup_search_indexes

sync-search-index INDEX: _postgres-ready
    {{compose}} run --rm api python manage.py sync_search_index {{INDEX}}

sync-all-search-indexes: _postgres-ready
    {{compose}} run --rm api python manage.py sync_all_search_indexes

clean:
    uvx ruff check --fix .

# Format code in place (ruff format)
format: _postgres-ready _require-env
    {{compose}} run --rm --user "$(id -u):$(id -g)" -e RUFF_CACHE_DIR=/tmp/.ruff_cache -e HOME=/tmp api ruff format .

# Mirrors the CI lint job (ruff check, ruff format --check, mypy).
lint: _postgres-ready _require-env
    {{compose}} run --rm -e RUFF_CACHE_DIR=/tmp/.ruff_cache api ruff check
    {{compose}} run --rm -e RUFF_CACHE_DIR=/tmp/.ruff_cache api ruff format --check .
    {{compose}} run --rm api mypy --cache-dir /tmp/.mypy_cache apps config

check-architecture:
    uv run python scripts/check_architecture_boundaries.py

celery_status: _postgres-ready
    {{compose}} run --rm api celery -A config inspect active
