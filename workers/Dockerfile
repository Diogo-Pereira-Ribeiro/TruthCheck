FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY worker.py .
COPY worker2.py .
COPY worker3.py .
CMD ["python", "worker.py"]
