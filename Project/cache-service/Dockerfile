FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    MODEL_DIR=/models

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download the embedding model at build time, not at every pod start
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/models')"

COPY main.py cache_pb2.py cache_pb2_grpc.py ./

RUN useradd --create-home appuser && chown -R appuser /models
USER appuser

# The model is already in the image, so no Hugging Face call when the pod starts
ENV HF_HUB_OFFLINE=1

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
