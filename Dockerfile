FROM python:3.12-slim

# pip3 包管理 + 常用工具
RUN pip3 install --no-cache-dir --upgrade pip setuptools wheel \
    && apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt
COPY app.py start.sh .

# DeployVera 通过 PORT 环境变量指定端口；本地默认 8000
ENV PORT=8000 PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["sh", "start.sh"]
