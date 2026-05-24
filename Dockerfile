# ---- stage 1: build the React app -----------------------------------------
FROM node:20-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ ./
# VITE_API_BASE is intentionally empty: the SPA and API share one origin,
# so the client calls /api/... on the same host it was served from.
RUN npm run build

# ---- stage 2: Django app that serves the built SPA + API -------------------
FROM python:3.12-slim AS app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
# Drop the built SPA where settings.FRONTEND_DIST expects it.
COPY --from=frontend /fe/dist ./frontend_dist

# Collect Django/DRF admin static into staticfiles for WhiteNoise.
RUN SECRET_KEY=build-time-only python manage.py collectstatic --noinput

# Render injects $PORT. migrate + seed (idempotent) run at start so a fresh
# database is usable immediately; then gunicorn serves everything.
CMD sh -c "python manage.py migrate --noinput && python manage.py seed && gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 120"
