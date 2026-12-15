FROM python:3.12-alpine
WORKDIR /app
COPY app.py .
# 默认北京时间；compose 里也可以再写 TZ 覆盖
RUN apk add --no-cache tzdata
ENV DATA_DIR=/data PYTHONUNBUFFERED=1 TZ=Asia/Shanghai
CMD ["python", "app.py"]
