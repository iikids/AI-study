FROM node:20-alpine AS builder

WORKDIR /src/web

ENV NODE_OPTIONS=--max-old-space-size=1024

COPY apps/web/package.json apps/web/package-lock.json* ./
RUN npm config set registry https://registry.npmmirror.com && \
    (npm ci --no-audit --no-fund || npm install --no-audit --no-fund)

COPY apps/web/ ./
RUN npm run build

FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY infra/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /src/web/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/nginx-health >/dev/null 2>&1 || exit 1
