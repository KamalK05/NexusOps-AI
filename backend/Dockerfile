FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/api ./api
COPY backend/src ./src
# Copy kb_docs outside /app/data so the Railway Volume doesn't hide them
COPY backend/data/kb_docs /app/kb_docs_seed

RUN mkdir -p data/kb_docs data/chroma_db data/sqlite-db logs

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health')" || exit 1

CMD ["sh", "-c", "mkdir -p /app/data/kb_docs /app/data/chroma_db /app/data/sqlite-db /app/logs && cp -rn /app/kb_docs_seed/. /app/data/kb_docs/ && exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]