FROM python:3.11-slim

# Install Stockfish
RUN apt-get update && apt-get install -y stockfish && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

ENV STOCKFISH_PATH=/usr/games/stockfish
ENV DATABASE_URL=sqlite:///./chess_coach.db
ENV ANALYSIS_DEPTH=20
ENV BLUNDER_THRESHOLD=200
ENV MISTAKE_THRESHOLD=100

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]