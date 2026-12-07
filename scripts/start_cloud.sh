#!/usr/bin/env bash
set -e

mkdir -p /app/data

echo "Pre-warming KSSR DSKP (2,316 standards) & textbook RAG index..."
python3 -c "from app.services.dskp_rag import DSKPRAGStore; s = DSKPRAGStore(auto_sync=True); print(f'Ready: {s.count()} DSKP chunks, {s.textbook_count()} textbook chunks')"

# Start Hermes Telegram Bot in the background if token is configured
if [ -n "${TELEGRAM_BOT_TOKEN:-}" ]; then
  echo "Starting Hermes Telegram Bridge in background..."
  python3 -u -m app.hermes_bot &
fi

# Start FastAPI Web App in the foreground on $PORT (default 8000)
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
