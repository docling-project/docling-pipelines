# syntax=docker/dockerfile:1
# Build targets for the Slack Kafka services. Build with the services/slack directory as the context:
#
#   docker build -f services/slack/Dockerfile --target bridge   -t slack-bridge   services/slack
#   docker build -f services/slack/Dockerfile --target router   -t slack-router   services/slack
#   docker build -f services/slack/Dockerfile --target replay   -t slack-replay   services/slack
#   docker build -f services/slack/Dockerfile --target answerer -t slack-answerer \
#     --build-arg DOCPIPE_BASE_IMAGE=docpipe-event-streaming:local services/slack
#
# The bridge, router and replay images hold no docpipe code: they install only the two pinned client libraries. The
# answerer image starts from the docpipe event-streaming image (built from deployments/docker/event-streaming), which
# already carries docpipe, Milvus, SQLAlchemy, Alembic and the Kafka client, and adds the Slack packages and slack-sdk.

ARG PYTHON_IMAGE=python:3.12.10-slim
ARG DOCPIPE_BASE_IMAGE=docpipe-event-streaming:local
ARG UV_VERSION=0.12.17

# Build the wheel of this project and download its pinned runtime dependencies (no docpipe).
FROM ${PYTHON_IMAGE} AS wheelhouse
ARG UV_VERSION
RUN pip install --no-cache-dir "uv==${UV_VERSION}"
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY docs/SLACK_EVENT_CONTRACTS_GUIDE.md ./docs/SLACK_EVENT_CONTRACTS_GUIDE.md
COPY contracts/slack_kafka_contracts ./contracts/slack_kafka_contracts
COPY common/slack_common ./common/slack_common
COPY bridge/slack_bridge ./bridge/slack_bridge
COPY router/slack_router ./router/slack_router
COPY replay/slack_replay ./replay/slack_replay
COPY answerer/slack_answerer ./answerer/slack_answerer
RUN uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file /build/requirements.txt \
    && pip wheel --no-cache-dir --no-deps --wheel-dir /wheels . \
    && pip wheel --no-cache-dir --no-deps --require-hashes --wheel-dir /wheels -r /build/requirements.txt

# The shared base of the three docpipe-free services.
FROM ${PYTHON_IMAGE} AS slack-base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=wheelhouse /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links /wheels /wheels/slack_kafka_services-*.whl \
    && rm -rf /wheels \
    && useradd --system --uid 1000 --no-create-home slack
USER 1000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('SLACK_HEALTH_PORT', '8080'), timeout=3)"]

FROM slack-base AS bridge
ENV SLACK_HEALTH_PORT=8081
EXPOSE 8081
ENTRYPOINT ["python", "-m", "slack_bridge.cli"]

FROM slack-base AS router
ENV SLACK_HEALTH_PORT=8082
EXPOSE 8082
# slack_router.gap_fill_cli is available in this image for a bounded history backfill.
ENTRYPOINT ["python", "-m", "slack_router.cli"]

FROM slack-base AS replay
ENV SLACK_HEALTH_PORT=8084
EXPOSE 8084
ENTRYPOINT ["python", "-m", "slack_replay.cli"]

# Install the Slack packages and slack-sdk beside the docpipe packages the base image already holds.
FROM wheelhouse AS answerer-site
RUN pip install --no-cache-dir --no-index --find-links /wheels --no-deps --target /opt/slack-site \
    /wheels/slack_kafka_services-*.whl /wheels/slack_sdk-*.whl

FROM ${DOCPIPE_BASE_IMAGE} AS answerer
USER root
COPY --from=answerer-site --chown=1000:0 /opt/slack-site /opt/slack-site
COPY --chown=1000:0 scripts/guard_no_xapp.py /opt/slack/guard_no_xapp.py
USER 1000
ENV PYTHONPATH=/opt/app-root/src:/opt/slack-site SLACK_HEALTH_PORT=8083 PYTHONUNBUFFERED=1
EXPOSE 8083
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('SLACK_HEALTH_PORT', '8083'), timeout=3)"]
ENTRYPOINT ["python", "-m", "slack_answerer.cli"]
CMD ["run"]
