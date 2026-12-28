# Linux environment for the spikes. Throwaway: the project's dev container (ADR 002) comes later.
FROM rust:1-slim-trixie AS rust
FROM ghcr.io/astral-sh/uv:latest AS uv

FROM node:24-trixie-slim
# WebKitGTK is the webview Tauri uses on Linux; xvfb gives it a virtual screen.
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl dbus-x11 file git libayatana-appindicator3-dev librsvg2-dev \
      libssl-dev libwebkit2gtk-4.1-dev libxdo-dev pkg-config procps python3 xauth xvfb \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust --chown=node:node /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH=/usr/local/cargo/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
USER node
RUN uv python install 3.10 3.11 3.12 3.13 3.14 3.15
WORKDIR /spikes
# Building and running AppImages (spike 4).
USER root
RUN apt-get update && apt-get install -y --no-install-recommends desktop-file-utils fuse3 patchelf xdg-utils \
    && rm -rf /var/lib/apt/lists/*
USER node
