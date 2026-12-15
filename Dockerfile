FROM python:3.12-alpine
WORKDIR /app
COPY app.py .
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python", "app.py"]
