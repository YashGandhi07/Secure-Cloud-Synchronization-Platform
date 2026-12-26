FROM python:3.14-slim-trixie AS base
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
COPY app app
COPY migrations migrations
FROM base AS test
COPY requirements-dev.txt ruff.toml ./
RUN pip install --no-cache-dir -r requirements-dev.txt -c constraints.txt
COPY tests tests
CMD ["pytest", "-q"]

FROM base AS release
ARG VERSION=dev
ENV PLATFORM_VERSION=$VERSION
RUN useradd --system --uid 10001 platform && mkdir /backups /objects && chown platform /backups /objects
USER platform
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
