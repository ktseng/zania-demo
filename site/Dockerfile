FROM node:24-bookworm-slim AS build
WORKDIR /app/site
COPY site/package*.json ./
RUN npm ci --no-audit --no-fund
COPY site/index.html site/tsconfig.json site/vite.config.ts ./
COPY site/src src
COPY site/public public
COPY examples/questions.json examples/security.pdf ../examples/
RUN npm run build

FROM nginxinc/nginx-unprivileged:stable-alpine
COPY site/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/site/dist /usr/share/nginx/html
EXPOSE 8080
STOPSIGNAL SIGQUIT
