# Build from the repository root:  docker build -f api/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY optimizer ./optimizer
COPY api/requirements.txt ./api/requirements.txt
RUN pip install --no-cache-dir -r api/requirements.txt ./optimizer
COPY api ./api
WORKDIR /srv/api
EXPOSE 8000
# One worker on purpose: the live engine keeps the simulation clock in this process.
# PORT is set by the host when the API runs online; 8000 otherwise.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips=*"]
