FROM ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa AS uv

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
# The app doesn't need pip, and leaving it out means less to patch.
RUN pip uninstall --yes --quiet --root-user-action=ignore pip \
 && useradd --uid 1000 --create-home scout \
 # Writable by any user, because compose can run the app as a different one.
 && install --directory --mode=1777 /data /config
COPY --from=build /build/.venv /build/.venv
ENV PATH=/build/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SHORTS_SCOUT_IN_DOCKER=1 \
    SHORTS_SCOUT_CONFIG_DIR=/config \
    SHORTS_SCOUT_DATA_DIR=/data
USER 1000:1000
VOLUME /data
ENTRYPOINT ["shorts-scout"]
CMD ["run"]
