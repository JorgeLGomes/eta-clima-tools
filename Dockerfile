FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY pyproject.toml README.md ./
COPY eta_clima_tools ./eta_clima_tools
RUN pip install --no-cache-dir ".[all]"
# remoto: só leitura por blocos, com limite de MB por pedido; auto/local guardam cópias em /dados
ENV ETA_API_MODO=remoto ETA_API_MAX_MB=2000 ETA_API_CONEXOES=8 \
    ETA_CLIMA_DADOS=/dados SISMOM_CACHE=/cache
VOLUME ["/dados", "/cache"]
EXPOSE 8000
CMD ["uvicorn", "eta_clima_tools.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
