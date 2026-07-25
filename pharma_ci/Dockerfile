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

# Encryption at rest — Fernet (AES128+HMAC) for provider API keys / OAuth tokens
# stored in ai_model_configs / transcription_configs (app/crypto.py). Pinned to the
# version already resolved transitively (scrapling/scrapegraphai) so this layer never
# downgrades it. Prebuilt manylinux cp311 wheels — no Rust build on python:3.11-slim.
RUN pip install --default-timeout=180 --retries 5 \
    cryptography==49.0.0

# Optional ML backend (P3 "torch path") — CPU-only PyTorch (~190MB wheel, NOT the
# ~2GB CUDA build). Powers app.forecast.torch_model.TorchOutcomeModel behind the
# OutcomeModel seam; the app degrades to the numpy logistic model if this is absent.
# Kept just before COPY so application-code edits don't re-trigger the download.
# torch 2.4.x supports NumPy 2.x (the image ships numpy 2.x); 2.2.x does not.
RUN pip install --default-timeout=600 --retries 5 \
    torch==2.4.1 --index-url https://download.pytorch.org/whl/cpu

# Export engine (P092-S001) — XLSX (openpyxl) + PPTX (python-pptx) renderers.
# New layer added last-before-COPY so every heavy layer above stays cached.
# python-docx drives the Stemline News Flash builder (skills/*/scripts/build_newsflash.py):
# unlike the MASH build_alert.py (pure stdlib, patches a .docx template in place), it composes
# the branded banner + bordered boxes from scratch. Without it every blocks-engine skill fails
# its render with ModuleNotFoundError: docx.
RUN pip install --default-timeout=180 --retries 5 \
    openpyxl==3.1.5 \
    python-pptx==1.0.2 \
    python-docx==1.1.2

# OCR engine for SCANNED regulatory PDFs — some FDA signed approval letters and foreign-agency
# documents have no text layer, so PyMuPDF's text read returns nothing. crawler.fetcher._ocr_pdf_text
# falls back to Tesseract (via PyMuPDF's get_textpage_ocr) only when a PDF's text layer is empty.
# Late apt layer so every heavy pip / browser layer above stays cached; the app degrades
# gracefully (logs once) if this is ever absent. TESSDATA_PREFIX matches Debian bookworm's
# tesseract 5 layout (python:3.11-slim).
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-eng \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ENV TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
# ffmpeg (above) is a pure codec/cutting tool — NOT a model — used to slice the
# finalized call audio into 20-min windows for Gemini (app/live/transcription.py).

# PDF renderer for the branded CI alerts. Every Stemline builder already ends with
# `to_pdf()` -> `libreoffice --headless --convert-to pdf`, and the runtime invokes
# those builders through their __main__ block — so the ONLY thing standing between
# us and the .pdf half of the deliverable is the binary being absent. Installing it
# needs no builder change.
#
# fonts-liberation is NOT optional: the builders set FONT="Arial", which does not
# exist on python:3.11-slim. With no metric-compatible face, LibreOffice substitutes
# a differently-proportioned font, the text reflows, and the branded layout (boxes,
# banner, highlight runs) drifts off its grid. Liberation Sans is metric-compatible
# with Arial, so the PDF matches the .docx.
#
# libreoffice-writer only (not the full suite), and no JRE — a plain docx->pdf
# conversion needs neither, and skipping them keeps this layer far smaller.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Claude Code CLI — the SUBSCRIPTION backend for the `document` profile
# (app/claude_subscription.py). The Anthropic SDK can only bill API credits; a
# Pro/Max plan's usage limits are reachable ONLY through this CLI, so the
# "run on my subscription" toggle needs the binary present IN the container.
#
# Node comes from the official image rather than apt: bookworm ships Node 18 and
# @anthropic-ai/claude-code wants 22+, and npm's engine check is a warning by
# default — so an apt-based build would go GREEN and then fail at runtime inside
# the alert path. engine-strict turns that warning into a build failure.
#
# Pinned, like every pip layer above: an unpinned global install would silently
# change the harness that writes client deliverables on each rebuild.
# Placed after every heavy layer so they stay cached, and before COPY so app-code
# edits don't re-run the npm install.
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm config set engine-strict true \
    && npm install -g --no-fund --no-audit @anthropic-ai/claude-code@2.1.207 \
    && npm cache clean --force \
    && node --version && claude --version

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
