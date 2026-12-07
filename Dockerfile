FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    HF_HOME=/data/hf_cache

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /data /app/logs

COPY requirements.txt packages.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir \
        --index-url https://download.pytorch.org/whl/cpu \
        --extra-index-url https://pypi.org/simple \
        torch==2.13.0+cpu \
    && python -m pip install --no-cache-dir -r requirements.txt

ENV OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    TORCH_NUM_THREADS=1 \
    TOKENIZERS_PARALLELISM=false \
    MALLOC_ARENA_MAX=2 \
    STREAMLIT_SERVER_FILE_WATCHER_TYPE=none \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

COPY app.py ./
COPY config ./config
COPY core ./core
COPY services ./services
COPY frontend ./frontend
COPY rag ./rag
COPY utils ./utils
COPY scripts ./scripts
COPY data/raw/data.txt ./data/raw/data.txt
COPY data/processed/data_cleaned.txt data/processed/college_master.csv data/processed/college_branch_mapping.csv data/processed/college_info.json ./data/processed/
COPY data/knowledge_base ./data/knowledge_base
COPY .streamlit ./.streamlit

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; port=int(os.environ.get('PORT','10000')); urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=3)"

CMD ["python", "scripts/start_production.py"]
