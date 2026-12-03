FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    HF_HOME=/data/hf_cache

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /data

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY app.py chatbot.py counselling.py conversation_state.py conversation_router.py \
     entity_extractor.py slot_filling.py followup_resolver.py recommendation_engine.py \
     college_data_service.py knowledge_service.py pdf_marksheet_service.py \
     saathi_logging.py startup_check.py start_production.py ./
COPY data.txt data_cleaned.txt college_master.csv college_branch_mapping.csv college_info.json ./
COPY rag ./rag
COPY knowledge_base ./knowledge_base
COPY .streamlit ./.streamlit

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; port=int(os.environ.get('PORT','10000')); urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=3)"

CMD ["python", "start_production.py"]
