# 安徽交科 · 企业自用流水查询软件 —— 飞牛 NAS / Docker 镜像
# 构建：docker compose up -d --build（在包含本文件的目录执行）
# 基础镜像默认走国内加速源 dockerproxy.net（实测可拉取 python:3.12-slim 及全部层）；
# 如该源在你的网络不可用，可换 docker.m.daocloud.io/library/python:3.12-slim 等，或能直连时用官方 python:3.12-slim。
ARG BASE_IMAGE=dockerproxy.net/library/python:3.12-slim
FROM ${BASE_IMAGE}
ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai \
    FINANCE_HOST=0.0.0.0 \
    FINANCE_PORT=8765 \
    FINANCE_NO_BROWSER=1 \
    FINANCE_TRUST_PROXY=1 \
    FINANCE_DB=/data/finance.db \
    FINANCE_DB_KEY_FILE=/data/.dbkey \
    FINANCE_SESSION_KEY_FILE=/data/.session_key

WORKDIR /app

# 说明：官方 python:*-slim 镜像自带 tzdata，设置 TZ=Asia/Shanghai 即为北京时间，无需 apt-get，减少 NAS 构建时的网络依赖

# 先装依赖（利用 Docker 层缓存，改代码不必重装依赖）
COPY requirements.txt ./
RUN pip install -i ${PIP_INDEX_URL} --trusted-host mirrors.aliyun.com -r requirements.txt

# 只拷贝运行所需源码与前端资源（不包含演示数据脚本、可执行文件、数据库、备份）
COPY app.py core.py crypto_store.py db.py exports.py parsers.py routes_analysis.py routes_approval.py routes_attachments.py routes_auth.py routes_backup.py routes_bark.py routes_bidding.py routes_business.py routes_general.py routes_invoice.py routes_ledger.py routes_loans.py routes_records.py ./
COPY templates ./templates
COPY static ./static

RUN mkdir -p /data /attachments
VOLUME ["/data", "/attachments"]
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3).status==200 else 1)"

CMD ["python", "-u", "app.py"]
