FROM python:3.12-slim

# libs do opencv
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[sync]"

RUN useradd --create-home --uid 10001 counter \
    && mkdir -p /app/data /app/models \
    && chown -R counter:counter /app
USER counter

ENV PC_API_HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1
EXPOSE 8000
VOLUME ["/app/data", "/app/models"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

CMD ["people-counter", "run", "--config", "/app/config.yaml"]
