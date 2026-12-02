FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app \
    && mkdir /data && chown app:app /data
COPY pyproject.toml alembic.ini ./
COPY src ./src
COPY alembic ./alembic
ARG PIP_INDEX_URL
RUN pip install --no-cache-dir .
USER app
EXPOSE 8000
CMD ["drop-viewer"]
