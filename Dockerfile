FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY industrial_ops/ industrial_ops/
COPY fixtures/ fixtures/
RUN pip install --no-cache-dir .
RUN useradd --uid 10001 --create-home app && mkdir -p /app/data && chown -R app:app /app/data
USER app
EXPOSE 8000
CMD ["uvicorn","industrial_ops.api:app","--host","0.0.0.0","--port","8000"]
