# API 镜像：构建上下文为仓库根目录
# docker build -f deploy/api.Dockerfile -t idca-api .
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# PDF 报告需内嵌中文字体（fpdf2 直接读 TTC），缺失时 PDF 导出返回 503
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-wqy-microhei \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖再拷源码，改业务代码不触发依赖层重建
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./
RUN uv sync --frozen --no-dev

# 首启自动迁移到最新版本，再起服务。
# 注意：迁移与运行时使用同一连接；若改成非超级用户运行，需先把租户上下文改为事务级，
# 否则 FORCE RLS 会让审查任务读不到 documents/segments（CR-20261227-002）。
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn idca.api.main:app --host 0.0.0.0 --port 8000"]
