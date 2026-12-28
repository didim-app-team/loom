FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM rust:1-bookworm AS backend
WORKDIR /src
COPY backend/Cargo.toml backend/Cargo.lock ./
RUN mkdir src \
 && echo 'fn main() {}' > src/main.rs \
 && touch src/lib.rs \
 && CARGO_BUILD_WARNINGS=allow cargo build --release --locked \
 && rm -rf src
COPY backend/src ./src
COPY backend/migrations ./migrations
RUN touch src/main.rs src/lib.rs \
 && cargo build --release --locked

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10001 loom \
 && mkdir /data \
 && chown 10001 /data
COPY --from=backend /src/target/release/loom_backend /usr/local/bin/loom_backend
COPY --from=frontend /src/dist /app/static
COPY skills /app/skills
ENV LOOM_LISTEN=0.0.0.0:8080 \
    LOOM_METADATA_URL=sqlite:/data/loom.db \
    LOOM_SKILLS_DIR=/app/skills \
    LOOM_STATIC_DIR=/app/static
USER 10001
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/loom_backend"]
