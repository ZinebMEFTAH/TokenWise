FROM python:3.12-slim

# Without this Python buffers its output and kubectl logs stays empty
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY main.py cache_pb2.py cache_pb2_grpc.py ./

RUN useradd --create-home appuser

USER appuser

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]