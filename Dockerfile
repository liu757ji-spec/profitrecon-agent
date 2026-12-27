FROM python:3.12-alpine

WORKDIR /app
COPY app.py /app/app.py

ENV PORT=8080 \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1

RUN adduser -D appuser && mkdir -p /data && chown appuser:appuser /data
USER appuser
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/health || exit 1

CMD ["python3", "/app/app.py"]
