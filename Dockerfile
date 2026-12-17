FROM python:3-slim

# Sculta (GPL-3.0-or-later, https://github.com/wrong-nebula/sculta) builds meshes for objects that
# village agents design. It runs as a separate program; the pinned release is checksum-verified.
ARG SCULTA_VERSION=0.4.6
ARG TARGETARCH
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OWS_SCULTA=/usr/local/bin/forma OWS_DB=/data/worlds.sqlite3
WORKDIR /app
RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) arch=x86_64; sum=28716daf052b2cbb61773b75af420fb7f5ccf04e3617fb230baa583d2966fcd4 ;; \
      arm64) arch=aarch64; sum=834b47f404d839d8c5e87c5c0948fba8868d5cf6e2d9c7588976b7ae2a8a8e51 ;; \
      *) echo "No Sculta build for ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/sculta.tgz')" \
      "https://github.com/wrong-nebula/sculta/releases/download/v${SCULTA_VERSION}/forma-linux-${arch}-musl.tar.gz"; \
    echo "${sum}  /tmp/sculta.tgz" | sha256sum -c -; \
    tar -xzf /tmp/sculta.tgz -C /usr/local/bin forma; \
    rm /tmp/sculta.tgz; \
    mkdir -p /usr/local/share/doc/sculta; \
    printf 'Sculta %s, unmodified, GPL-3.0-or-later.\nSource: https://github.com/wrong-nebula/sculta/tree/v%s\n' \
      "${SCULTA_VERSION}" "${SCULTA_VERSION}" > /usr/local/share/doc/sculta/NOTICE; \
    forma version
RUN mkdir /data && chown 10001:10001 /data
COPY simulator/ simulator/
COPY world_adapter/ world_adapter/
COPY worlds/ worlds/
COPY guide/ guide/
COPY examples/ examples/

USER 10001:10001
EXPOSE 8081 8084
CMD ["python", "-m", "simulator", "start", "--bind", "0.0.0.0", "--port", "8084"]
