# syntax=docker/dockerfile:1
FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017 AS build
WORKDIR /src
RUN pip install --no-cache-dir uv==0.14.0
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY industrial_ops/ industrial_ops/
RUN uv sync --frozen --no-default-groups --no-editable
# The pinned model, 134 MB, checked by SHA-256. Skip it with --build-arg WITH_MODEL=0 to run on keyword rules.
ARG WITH_MODEL=1
ENV INDUSTRIAL_OPS_EMBEDDING_DIR=/opt/model
RUN mkdir -p /opt/model && if [ "$WITH_MODEL" = 1 ]; then /opt/venv/bin/python -m industrial_ops.cli fetch-model; fi

FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017
RUN useradd --uid 1000 --create-home app && install -d -o app -g app /data
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/model /opt/model
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 INDUSTRIAL_OPS_EMBEDDING_DIR=/opt/model INDUSTRIAL_OPS_DB=/data/industrial_ops.sqlite3
USER app
# Local credentials and the database are written here, never into the image.
WORKDIR /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2)"]
# 0.0.0.0 is inside the container. Compose publishes the port on 127.0.0.1 of the host only.
CMD ["python", "-m", "industrial_ops.cli", "demo", "--host", "0.0.0.0"]
