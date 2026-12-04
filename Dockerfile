FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1

ENV PORT=8000 \
  NUM_WORKERS=3 \
  TIMEOUT=300

# libpq5: needed by psycopg; postgresql-client: dbshell; gettext: makemessages
RUN apt-get update \
  && apt-get -y upgrade \
  && apt-get install -y --no-install-recommends libpq5 postgresql-client gettext \
  && rm -rf /var/lib/apt/lists/*

RUN addgroup --system --gid 1000 django \
  && adduser --system --uid 1000 --ingroup django --home /home/django django

WORKDIR /app

# install python packages into the system python; uv itself is not kept
# dev images: --build-arg UV_SYNC_ARGS= (adds debug toolbar, ruff, coverage)
COPY pyproject.toml uv.lock ./
ARG UV_SYNC_ARGS=--no-dev
RUN --mount=type=cache,target=/root/.cache \
  pip install --target /tmp/uv uv \
  && UV_PROJECT_ENVIRONMENT=/usr/local UV_LINK_MODE=copy /tmp/uv/bin/uv sync $UV_SYNC_ARGS --locked \
  && rm -rf /tmp/uv

COPY --chmod=755 docker-entrypoint.sh /docker-entrypoint.sh
COPY --chown=django:django . /app
RUN mkdir -p media static && chown django:django . media static

USER django

# runs collectstatic and migrate on start
ENTRYPOINT ["/docker-entrypoint.sh"]

CMD exec gunicorn  --bind 0.0.0.0:$PORT \
    --timeout $TIMEOUT \
    --workers $NUM_WORKERS \
    --access-logfile - \
    turtlenest.wsgi:application
