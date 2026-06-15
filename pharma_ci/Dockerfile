FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libxml2-dev \
    libxslt1-dev \
    libssl-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip

# Each group is a separate layer — the failing one shows in the Docker output.
# Core ORM / DB
RUN pip install --default-timeout=180 --retries 5 \
    sqlalchemy==2.0.30 \
    alembic==1.13.1 \
    psycopg2-binary==2.9.9 \
    pgvector==0.2.5 \
    pydantic==2.7.1 \
    pydantic-settings==2.2.1 \
    python-dotenv==1.0.1

# API
RUN pip install --default-timeout=180 --retries 5 \
    fastapi==0.111.0 \
    uvicorn==0.29.0 \
    httpx==0.27.0

# Crawling
RUN pip install --default-timeout=180 --retries 5 \
    trafilatura==1.9.0 \
    feedparser==6.0.11 \
    beautifulsoup4==4.12.3 \
    googlenewsdecoder==0.1.7

RUN pip install --default-timeout=180 --retries 5 \
    scrapy==2.11.1

# Stealth scraping: Scrapling (curl_cffi TLS-impersonation Fetcher + stealth
# browser) and Scrapegraph-ai (LLM-driven extraction). Separate layer so a
# failure here is isolated and these heavy deps stay cached on code changes.
RUN pip install --default-timeout=300 --retries 5 \
    "scrapling[fetchers]>=0.4.8" \
    "scrapegraphai>=1.76.0"

# Download the stealth browser, its OS dependencies, and fingerprint data.
# This is the heaviest layer (~1GB) — kept after the pip layers so editing
# application code never re-triggers the browser download.
RUN apt-get update \
    && scrapling install \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Task queue
RUN pip install --default-timeout=180 --retries 5 \
    celery==5.4.0 \
    redis==5.0.4 \
    kombu==5.3.4 \
    flower==2.0.1

# Storage
RUN pip install --default-timeout=180 --retries 5 \
    boto3==1.34.100 \
    minio==7.2.7

# LLM — multi-provider. openai also drives the local Ollama path.
RUN pip install --default-timeout=180 --retries 5 \
    "openai>=1.50,<2" \
    "anthropic>=0.39,<1" \
    "google-genai>=1.0,<2"

# Utilities. lxml_html_clean is REQUIRED: lxml 5.x split out lxml.html.clean,
# which trafilatura's justext dependency imports — without it trafilatura raises
# ImportError and every full-text extraction silently returns 0 words. Kept in
# this late layer so the heavy browser layer above stays cached.
RUN pip install --default-timeout=180 --retries 5 \
    tenacity==8.3.0 \
    python-slugify==8.0.4 \
    langdetect==1.0.9 \
    xxhash==3.4.1 \
    PyYAML==6.0.1 \
    lxml_html_clean \
    PyMuPDF \
    ijson==3.3.0

# Auth — team login / RBAC layer (kept in this late layer so the heavy browser
# layer above stays cached). bcrypt = password hashing, PyJWT = stateless
# session tokens, python-multipart = OAuth2 form parsing for the login endpoint.
RUN pip install --default-timeout=180 --retries 5 \
    PyJWT==2.8.0 \
    bcrypt==4.1.3 \
    python-multipart==0.0.9

# Optional ML backend (P3 "torch path") — CPU-only PyTorch (~190MB wheel, NOT the
# ~2GB CUDA build). Powers app.forecast.torch_model.TorchOutcomeModel behind the
# OutcomeModel seam; the app degrades to the numpy logistic model if this is absent.
# Kept just before COPY so application-code edits don't re-trigger the download.
# torch 2.4.x supports NumPy 2.x (the image ships numpy 2.x); 2.2.x does not.
RUN pip install --default-timeout=600 --retries 5 \
    torch==2.4.1 --index-url https://download.pytorch.org/whl/cpu

# Export engine (P092-S001) — XLSX (openpyxl) + PPTX (python-pptx) renderers.
# New layer added last-before-COPY so every heavy layer above stays cached.
RUN pip install --default-timeout=180 --retries 5 \
    openpyxl==3.1.5 \
    python-pptx==1.0.2

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
