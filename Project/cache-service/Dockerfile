FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

# CPU-only PyTorch: the default wheel also ships the CUDA libraries (several GB)
RUN pip install --no-cache-dir torch \
    --index-url https://download.pytorch.org/whl/cpu

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]