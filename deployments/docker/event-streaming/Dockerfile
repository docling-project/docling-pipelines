FROM registry.access.redhat.com/ubi9/python-312 AS backend-builder

USER root
WORKDIR /opt/app-root

RUN pip install --no-cache-dir uv

COPY slim/pyproject.toml slim/uv.lock ./slim/
RUN uv venv --python /usr/bin/python3.12 /opt/docpipe-venv && \
    uv export --project slim --locked --no-dev --extra event-streaming --no-emit-project \
        --format pylock.toml --output-file pylock.toml && \
    uv pip install --python /opt/docpipe-venv/bin/python \
        --no-cache --require-hashes -r pylock.toml

FROM registry.access.redhat.com/ubi9/python-312-minimal

USER root
RUN microdnf install -y --nodocs --setopt=install_weak_deps=0 \
        mesa-libGL openldap libgomp && \
    microdnf clean all && \
    useradd -m -u 1000 docpipe

COPY --from=backend-builder --chown=1000:0 /opt/docpipe-venv/ /opt/docpipe-venv/
COPY --chown=1000:0 src/docpipe/ /opt/app-root/src/docpipe/

# Allow runtime downloads and storage writes under the supported data paths.
RUN mkdir -p \
        /opt/app-root/nltk_data \
        /opt/app-root/data \
        /opt/app-root/src/data \
        /data && \
    chown -R docpipe:root \
        /opt/app-root/nltk_data \
        /opt/app-root/data \
        /opt/app-root/src/data \
        /data

WORKDIR /opt/app-root/src
USER docpipe
ENV PYTHONPATH=/opt/app-root/src
ENV VIRTUAL_ENV=/opt/docpipe-venv
ENV PATH=/opt/docpipe-venv/bin:$PATH

EXPOSE 8080
CMD ["python", "-m", "uvicorn", "docpipe.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
