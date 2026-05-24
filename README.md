# Breathe ESG — emissions ingestion & review prototype

A Django REST + React prototype that ingests emissions/activity data from three
source types (SAP fuel & procurement, utility electricity, corporate travel),
normalises it, and gives an analyst a review dashboard to see what came in, what
failed, what looks suspicious, and approve rows before they lock for audit.

The reasoning behind the build is in four docs, in order of weight:
[MODEL.md](MODEL.md) · [DECISIONS.md](DECISIONS.md) ·
[SOURCES.md](SOURCES.md) · [TRADEOFFS.md](TRADEOFFS.md).

## Architecture in one paragraph

Each upload becomes an `IngestionBatch`. Every source row is stored verbatim and
immutable as a `RawRecord`, and its normalised, computable interpretation as an
`ActivityRecord` (canonical units, a stamped emission factor, a stored CO₂e, a
review status). The raw/canonical split is what makes "which source, when, was it
edited" answerable structurally. Suspicious rows get `ValidationFlag`s split into
*block* (wrong math — can't be approved) and *warn* (plausible but worth a look).
Approval locks a row server-side; every change writes an append-only `AuditEvent`.
Tenancy is a row-level `organization` FK plus a verified `X-Org-Id` filter on
every query. In production the React build is served by Django/WhiteNoise from one
origin, so there is no CORS to configure.

## Demo logins

| user | password | role | can |
|------|----------|------|-----|
| `analyst` | `analyst12345` | analyst | review, edit, approve, reject (Acme only) |
| `admin` | `admin12345` | admin | all of the above + reopen locked rows; Django admin |

The seed creates two orgs (Acme and Globex) so tenant isolation is testable — the
analyst belongs only to Acme.

## Run locally

**Backend** (Python 3.12):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed           # creates orgs, users, factors, ingests samples
python manage.py runserver
```

**Frontend** (Node 20), in a second terminal:

```bash
cd frontend
npm install
npm run dev                     # Vite dev server, proxies /api to :8000
```

Open the Vite URL (http://localhost:5173), sign in as `analyst`. In dev the
frontend talks to Django through Vite's proxy, so no extra config is needed.

## Run the production build locally (single origin)

This mirrors how it's deployed — Django serves the built SPA:

```bash
cd frontend && npm install && npm run build
cd ../backend
cp -r ../frontend/dist ./frontend_dist
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate && python manage.py seed
DEBUG=false ALLOWED_HOSTS=127.0.0.1 gunicorn config.wsgi --bind 127.0.0.1:8000
```

Now the whole app — UI, API, and `/admin` — is on http://127.0.0.1:8000.

## Deploy (Render)

Deployment uses a multi-stage [`Dockerfile`](Dockerfile): a Node stage builds the
React app, a Python stage installs Django and serves the built SPA + API with
gunicorn. [`render.yaml`](render.yaml) provisions the web service and a free
Postgres database and wires them together.

1. Push this repo to GitHub.
2. In Render: **New → Blueprint**, select the repo. It reads `render.yaml`,
   builds the image, creates the database, and injects `DATABASE_URL`,
   `SECRET_KEY`, `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS`.
3. On first boot the container runs `migrate` and `seed` (idempotent — it won't
   re-ingest samples on redeploys), then starts gunicorn.
4. Visit the service URL and sign in with the demo logins above.

No `VITE_API_BASE` is needed because the SPA and API share one origin. If you
ever split them onto two hosts instead, set `VITE_API_BASE` to the backend origin
at build time and set `CORS_ALLOWED_ORIGINS` on the backend.

## Environment variables

| var | purpose | default |
|-----|---------|---------|
| `SECRET_KEY` | Django secret | insecure dev key |
| `DEBUG` | debug mode | `true` |
| `DATABASE_URL` | Postgres URL | SQLite file |
| `ALLOWED_HOSTS` | comma list | `*` |
| `CSRF_TRUSTED_ORIGINS` | comma list, for admin over HTTPS | empty |
| `CORS_ALLOWED_ORIGINS` | only if frontend is a separate origin | empty |
| `FRONTEND_DIST` | path to the built SPA | `backend/frontend_dist` |

## Layout

```
backend/
  config/            settings, urls (API + SPA catch-all), wsgi
  core/              models, serializers, views (review API), permissions, admin, seed
  ingestion/         parsers (sap/utility/travel), reference (units, airports),
                     normalize, validate, service (orchestration), upload view
  samples/           the three sample files the seed ingests
frontend/
  src/pages/         Login, Dashboard (table + review drawer), Upload
  src/api.js         single API client (attaches token + X-Org-Id)
Dockerfile           multi-stage build (Node → Python)
render.yaml          Render blueprint (web service + Postgres)
MODEL.md DECISIONS.md SOURCES.md TRADEOFFS.md
```
