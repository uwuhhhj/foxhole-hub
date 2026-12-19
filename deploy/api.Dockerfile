FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/services/api
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: -r requirements-runtime.txt
COPY alembic.ini LICENSE ./
COPY database/ database/
COPY services/api/hub/ services/api/hub/
COPY migration/legacy.py migration/
COPY packages/game-data/valid_names.json packages/game-data/regions.json packages/game-data/aliases.json \
    packages/game-data/items.json packages/game-data/recipes.json packages/game-data/production.json \
    packages/game-data/normalize.py packages/game-data/
COPY packages/game-data/sync/game_template.json packages/game-data/sync/map_towns.json packages/game-data/sync/
COPY scripts/grants.py scripts/init_admin.py scripts/
USER 10001:10001
CMD ["uvicorn","hub.main:app","--host","0.0.0.0","--port","8000","--forwarded-allow-ips","*","--no-access-log","--limit-concurrency","28"]
