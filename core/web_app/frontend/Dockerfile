# syntax=docker/dockerfile:1
#
# Frontend image: builds the Vite app, then serves the static files with nginx,
# which also forwards /api/ requests to the backend service (see nginx.conf).
# Build from the workspace root, since the lockfile lives there:
#
#   docker build -f frontend/Dockerfile -t financial-rag-frontend .     (from core/web_app)
#
# or, from the repository root, `docker compose build frontend`.

# Keep in sync with core/web_app/.nvmrc.
ARG NODE_VERSION=26.13.1

# ---- build: install dependencies and bundle the app
FROM node:${NODE_VERSION}-slim AS build
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
# npm ci checks the lockfile against every workspace's package.json.
COPY backend/package.json backend/
COPY frontend/package.json frontend/
RUN npm ci --workspace=@financial-rag/frontend
COPY tsconfig.base.json ./
COPY frontend/ frontend/
# Optional: bake in a backend on another origin. Empty means same origin through nginx.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build --workspace=@financial-rag/frontend

# ---- runtime: static files behind nginx, running as a non-root user
FROM nginxinc/nginx-unprivileged:1.29-alpine AS runtime
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -q --spider http://127.0.0.1:8080/ || exit 1
