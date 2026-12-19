FROM node:20-alpine AS build
WORKDIR /srv/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY shared/ /srv/shared/
COPY frontend/ ./
RUN npm run build:only

FROM nginx:1.27-alpine
COPY --from=build /srv/frontend/dist /usr/share/nginx/html
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
