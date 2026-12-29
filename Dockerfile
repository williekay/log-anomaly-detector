FROM python:3.12-slim
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY src ./src
RUN useradd --create-home appuser && mkdir -p /data && chown appuser /data
RUN chmod -R a+rX /app
USER appuser
ENV LOG_ANOMALY_HOST=0.0.0.0 LOG_ANOMALY_PORT=8080 LOG_ANOMALY_DATABASE_PATH=/data/log-anomaly.db
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')"
CMD ["python", "-m", "log_anomaly_detector", "serve"]
