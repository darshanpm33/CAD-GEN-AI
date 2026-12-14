FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CADGEN_ENV=production \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    MPLBACKEND=Agg

# System libraries required on Debian Linux for OpenCASCADE (cadquery-ocp), VTK, Matplotlib & fonts
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglu1-mesa \
    libglib2.0-0 \
    libxrender1 \
    libxext6 \
    libx11-6 \
    libsm6 \
    libice6 \
    libxt6 \
    libxi6 \
    libexpat1 \
    libfontconfig1 \
    libfreetype6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-prod.txt .
RUN pip install --no-cache-dir --no-compile --default-timeout=300 --retries 10 -r requirements-prod.txt \
    && find /usr/local/lib/python3.11/site-packages -type d \( -name 'tests' -o -name 'test' \) -prune -exec rm -rf {} + \
    && find /usr/local/lib/python3.11/site-packages -name '*.pyi' -delete

COPY app ./app
COPY config ./config
COPY core ./core
COPY benchmarks ./benchmarks
COPY .streamlit ./.streamlit

RUN useradd -m -u 1001 cadgen && mkdir -p /app/exports /app/logs /app/data && chown -R cadgen:cadgen /app
USER cadgen

EXPOSE 8501 10000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('PORT', '8501'); urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=5).read()" || exit 1

# Respect Render's dynamic PORT env var while keeping 8501 default for local Docker runs
CMD ["sh", "-c", "exec streamlit run app/main.py --server.address=0.0.0.0 --server.port=${PORT:-8501} --server.headless=true --browser.gatherUsageStats=false"]
