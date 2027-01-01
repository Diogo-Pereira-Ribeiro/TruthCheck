
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY worker.py .
COPY worker2.py .
COPY worker3.py .

COPY linguistic_analyzer.py .
COPY claim_verifier.py .
COPY image_analyzer.py .
COPY image_search.py .
COPY image_forensics.py .

CMD ["python", "worker.py"]
