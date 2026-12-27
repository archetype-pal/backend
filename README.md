# Archetype

Backend APIs and services for the Archetype stack — revamped successor to [DigiPal](https://github.com/kcl-ddh/digipal).

See [CONTRIBUTING.md](CONTRIBUTING.md) before contributing: workflow, the checks CI runs, code guardrails and releases. Coding agents also read [AGENTS.md](AGENTS.md).

## Stack

- **Database:** PostgreSQL 19
- **Search:** Meilisearch
- **IIIF:** [SIPI](https://github.com/dasch-swiss/sipi)
- **API:** Django 6.1 / Django REST Framework, Celery (Python 3.15, uv, Docker Compose)

API docs: `/api/v1/docs/` (Swagger UI), schema at `/api/v1/schema/`.

---

## Quick start

The backend runs in Docker Compose. Use the [justfile](justfile) recipes; `just` lists them all.

1. Copy env: `cp config/test.env config/.env`
2. Start services: `just up` (or `just up-bg` for background)
3. First run: `just migrate`, then `just sync-all-search-indexes` to create and fill the search indexes
4. Create the first admin account, since a new database has none: `docker compose --env-file config/.env run --rm api python manage.py createsuperuser`

The API is then on `http://localhost:8000`. Calling `docker compose` directly needs `--env-file config/.env`; the recipes pass it for you.

Works on Linux, macOS (Apple Silicon included — every image is multi-arch),
and Windows. On Windows run commands from WSL2 (recommended) or Git Bash so
`just` and the shell recipes work.

A local database from PostgreSQL 18 has to be copied once: `just postgres-upgrade-18-to-19`. It keeps the old volume, and the recipes refuse to start on an empty database until you have run it. To start afresh instead, remove the old volume: `just down && docker volume rm archetype-dev_postgres18`.

### Testing

- Full suite with the coverage gate CI enforces (Postgres + Meilisearch): `just coverage`
- Full suite without coverage: `just pytest`
- Fast focused tests (annotations + search services, SQLite in the api container): `just pytest-focused`
- Search-only tests: `just pytest-search`
- On the host, without Docker: `uv run pytest`. `conftest.py` switches to SQLite outside a container, and the search API tests that need a live Meilisearch skip.

### Runtime environment contract

- `config/test.env` is the template for `config/.env` and the env the test recipes run with; every other recipe uses `config/.env`.
- `config/settings.py` reads `config/.env` on the host too (explicit container env wins). Its service URLs use in-network hostnames (`postgres`, `meilisearch`, `redis`) that do not resolve on the host, so a host-native `python manage.py` starts but fails on the first connection. Host-native tests work because they use SQLite.
- `DEBUG=false` turns on secure cookies, SSL redirect and HSTS (`SECURE_SSL_REDIRECT` and `SECURE_HSTS_SECONDS` override the last two), and startup fails if `SECRET_KEY` is unset or the insecure default.

## Deploy

Image: [GitHub Packages](https://github.com/orgs/archetype-pal/packages/container/package/backend). Staging/production deployments are orchestrated by the [infrastructure repo](https://github.com/archetype-pal/infrastructure) — `compose.yaml` in this repo is for local development and CI only. How a merge becomes an image is in [CONTRIBUTING.md](CONTRIBUTING.md#releases).

### Production checklist

The infrastructure repo's `env_file.example` is the full deployment env. Before running in production, ensure:

- **SECRET_KEY** — Set a strong random value; never use the default or values from `config/test.env`.
- **DEBUG** — Set to `false`.
- **ALLOWED_HOSTS** — Set to your domain(s), e.g. `yourdomain.com,api.yourdomain.com`.
- **DATABASE_URL** — Production Postgres URL (user, password, host, port, dbname). If unset, Django falls back to a SQLite file (`local.db`) without complaint.
- **CORS_ALLOWED_ORIGINS** / **CSRF_TRUSTED_ORIGINS** — Your frontend/origin URLs.
- **CELERY_BROKER_URL** / **CELERY_RESULT_BACKEND** — Redis URL. Celery is required: it runs search sync, reindexing and upload ingest.
- **MEILISEARCH_API_KEY** — Meilisearch's master key when it runs with one (recommended in production).
- **IIIF_HOST** — The browser-facing SIPI URL. Search documents carry image URLs, so reindex after changing it.
- **ADMIN_EMAILS** / **EMAIL_HOST** (and related `EMAIL_*` vars) — Set to receive email on uncaught backend errors (traceback + request info) via Django's `mail_admins` logging handler. Left blank/console-backend in dev and CI.

## Further documentation

- [`docs/search-architecture.md`](docs/search-architecture.md) — how the search modules fit together; read it before adding an index type.
- [`docs/search-operations.md`](docs/search-operations.md) — runbook for indexing, health checks and incident recovery.
- [`docs/architecture-proposal.md`](docs/architecture-proposal.md) — assessment of the current structure and the proposed target architecture (modular monolith, change log + projections, split entrypoints).
- [`docs/refactor-roadmap.md`](docs/refactor-roadmap.md) — what is still open after the consolidation pass.
- [`docs/tei-backup-migration.md`](docs/tei-backup-migration.md) — a one-off procedure.
- Deployment, backup and runtime incidents: the [infrastructure repo](https://github.com/archetype-pal/infrastructure) (`docs/` there).

## Acknowledgements

The DigiPal project runs on the [Archetype 3](https://archetype-pal.ink/) platform which was developed in collaboration between the University of Glasgow, and [AOROC](https://archeo.ens.fr/) at the [École Pratique des Hautes Études – Université PSL](https://www.ephe.psl.eu/) / [Biblissima+](https://projet.biblissima.fr) (Paris, France). Biblissima+ receives funding from the French state managed by the [Agence Nationale de Recherche](http://anr.fr/) under the Programme d’investissements d’avenir (France 2030), under grant no. ANR-21-ESRE-0005.

The DigiPal project (Archetype versions 1 and 2) was originally developed at the [Department of Digital Humanities](http://www.kcl.ac.uk/ddh) at King's College London and was funded by the [European Research Council](http://erc.europa.eu/) (ERC) as part of the European Union [Seventh Framework Programme (FP7)](http://cordis.europa.eu/fp7/home_en.html) under [grant agreement n° 263751](https://cordis.europa.eu/project/id/263751). The DigiPal project ran from 2010 to 2014. From 2014–2025, the site was hosted and maintained by the King's Department of Digital Humanities, then the King's Digital Lab under a Service Level Agreement.

## License

Licensed under the [GNU Affero General Public License v3.0](LICENSE).
