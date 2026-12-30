FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock README.md ./
COPY sleeve_notes/ ./sleeve_notes/
COPY webapp/ ./webapp/

# Exactly the versions in uv.lock, checked by hash: the same ones CI tested.
RUN pip install "uv==0.13.4" && \
    uv export --quiet --locked --no-dev --extra audio --no-emit-project -o /tmp/requirements.txt && \
    pip install --require-hashes -r /tmp/requirements.txt && \
    pip install --no-deps .

WORKDIR /app/webapp

EXPOSE 8000

CMD python manage.py migrate --noinput && \
    exec gunicorn sleevenotes_app.wsgi:application \
        --bind 0.0.0.0:${PORT:-8000} \
        --workers 2 \
        --access-logfile - \
        --error-logfile -
