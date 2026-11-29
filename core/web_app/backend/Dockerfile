# syntax=docker/dockerfile:1
#
# Backend API image. Build from the workspace root, since the lockfile lives there:
#
#   docker build -f backend/Dockerfile -t financial-rag-backend .     (from core/web_app)
#
# or, from the repository root, `docker compose build backend`.

# Keep in sync with core/web_app/.nvmrc. Debian slim, not Alpine: onnxruntime-node
# (used to embed prompts) ships glibc binaries only.
ARG NODE_VERSION=26.13.1

FROM node:${NODE_VERSION}-slim AS base
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
COPY backend/package.json backend/
# npm ci checks the lockfile against every workspace's package.json.
COPY frontend/package.json frontend/

# ---- build: compile TypeScript with the dev dependencies
FROM base AS build
RUN npm ci --workspace=@financial-rag/backend
COPY tsconfig.base.json ./
COPY backend/tsconfig.json backend/
COPY backend/src backend/src
RUN npm run build --workspace=@financial-rag/backend

# ---- deps: production dependencies only
FROM base AS deps
RUN npm ci --workspace=@financial-rag/backend --omit=dev
# onnxruntime-node ships native binaries for every OS and CPU (~290 MB). Keep
# only the Linux build for this image's architecture.
ARG TARGETARCH
RUN cd node_modules/onnxruntime-node/bin/napi-v6 \
 && keep="$([ "$TARGETARCH" = arm64 ] && echo arm64 || echo x64)" \
 && rm -rf darwin win32 \
 && find linux -mindepth 1 -maxdepth 1 ! -name "$keep" -exec rm -rf {} + \
 && test -f "linux/$keep/onnxruntime_binding.node"

# ---- runtime
FROM base AS runtime
ENV NODE_ENV=production
COPY --from=deps /app/node_modules ./node_modules
COPY --from=build /app/backend/dist ./backend/dist
WORKDIR /app/backend

# Download the embedding model now, so containers start without fetching it
# from Hugging Face. transformers.js caches it inside node_modules.
RUN node --input-type=module -e "await (await import('./dist/services/embedder.js')).warmUpEmbedder()"

USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["node", "-e", "fetch(`http://localhost:${process.env.PORT ?? 3000}/health`).then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
# Run node directly rather than through npm, so it receives SIGTERM from `docker stop`.
CMD ["node", "--enable-source-maps", "dist/index.js"]
