# The Linux dev environment: Python, Node, Rust and what Tauri needs.
FROM rust:1-slim-trixie AS rust
RUN rustup component add clippy rustfmt
FROM ghcr.io/astral-sh/uv:0.13 AS uv

FROM node:24-trixie-slim
# WebKitGTK is the webview Tauri uses on Linux; xvfb is a virtual screen, to run the app without a
# desktop; webkit2gtk-driver lets desktop/check-app.mjs look inside it; the last line is for
# building AppImages.
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl dbus-x11 file git libayatana-appindicator3-dev librsvg2-dev \
      libssl-dev libwebkit2gtk-4.1-dev libxdo-dev openssh-client pkg-config procps webkit2gtk-driver xauth xvfb \
      desktop-file-utils fuse3 patchelf xdg-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust --chown=node:node /usr/local/cargo /usr/local/cargo
RUN npm install -g pnpm@12.31.0

# Installed packages and builds stay out of the mounted checkout, which may hold the Windows ones.
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH=/usr/local/cargo/bin:$PATH \
    UV_PROJECT_ENVIRONMENT=/home/node/venv UV_LINK_MODE=copy CARGO_TARGET_DIR=/home/node/target \
    NG_CLI_ANALYTICS=false
# The folders that docker-compose.yml puts volumes on must exist and belong to the user.
RUN mkdir -p /home/node/venv /home/node/target /workspace/desktop/gen \
      /workspace/node_modules /workspace/frontend/sdk/node_modules /workspace/frontend/shell/node_modules \
    && chown -R node:node /home/node /workspace
USER node
WORKDIR /workspace
