FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends age tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY catalog.py collect.py sources.py storage.py ./
USER 10001:10001
ENTRYPOINT ["python", "-Bu", "collect.py"]
CMD ["serve"]
