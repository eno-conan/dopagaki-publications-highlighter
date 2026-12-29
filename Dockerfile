# Cloud Run 版（Issue #33）のコンテナ。画面（web.py）と、取り込み・見張りの Job が同じイメージを使う。
# 依存: Python 3.14 / uv / PyMuPDF / Claude Code CLI（claude -p） / GitHub CLI（gh）

# Python は 3.14 のまま上げない（3.15 には、PyMuPDF が使う onnxruntime の wheel がまだ無く、uv sync が失敗する）。
# 上げるときは、onnxruntime が対応してから、手で行う（Dependabot には、.github/dependabot.yml で止めてある）
FROM python:3.14-slim-bookworm

# uv（バージョンを固定して、再現できるようにする）
COPY --from=ghcr.io/astral-sh/uv:0.9.8 /uv /uvx /usr/local/bin/

# Node.js（Claude Code CLI 用）と GitHub CLI
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg git \
    && curl -fsSL https://deb.nodesource.com/setup_26.x | bash - \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends nodejs gh \
    && npm install -g @anthropic-ai/claude-code \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

# root で動かさない（Claude Code は、root だと一部の権限モードを断る）
RUN useradd --create-home --uid 1000 app
USER app
WORKDIR /home/app/repo

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/home/app/venv \
    PYTHONUNBUFFERED=1

# 依存だけ先に入れる（app/ の中身を変えても、ここはキャッシュが効く）
COPY --chown=app:app app/pyproject.toml app/uv.lock app/
RUN uv sync --directory app --frozen --no-dev

# Web ページを PDF にする Chromium（web_to_pdf.py）。root で、必要なライブラリごと入れる
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN uv run --frozen --directory app --no-dev playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX /opt/pw-browsers
USER app

COPY --chown=app:app app/ app/
COPY --chown=app:app AGENTS.md CLAUDE.md CONTRIBUTING.md README.md ./
COPY --chown=app:app docs/ docs/

# 作業フォルダ。Cloud Run では、GCS をここにマウントして上書きする
RUN mkdir -p inbox output work-reading work-dev

# Cloud Run は PORT を渡す。画面の待ち受け先は、このあと web.py 側で環境変数から読めるようにする
ENV PORT=8080
EXPOSE 8080

CMD ["uv", "run", "--directory", "app", "--no-dev", "python", "web.py", "--no-browser"]
