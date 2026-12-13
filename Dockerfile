FROM python:3.12-alpine

WORKDIR /app
COPY pyproject.toml README.md ./
COPY delest ./delest
RUN pip install --no-cache-dir . && python -I -m delest --selftest

# The server's version (tags v1.2.3; app-v… are the Android app's). Set by
# the Docker workflow; updock reads DELEST_VERSION, or the OCI label.
ARG DELEST_VERSION=dev
ENV DELEST_VERSION=${DELEST_VERSION}
LABEL org.opencontainers.image.version=${DELEST_VERSION}

ENV DELEST_CONFIG_DIR=/config DELEST_PORT=8098 DELEST_HOOK_PORT=8090
VOLUME /config
# 8098: the page (LAN). 8090: the hook, for containers on the same network only.
EXPOSE 8098

CMD ["python", "-u", "-m", "delest"]
