FROM node:22-alpine AS build

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

# 브라우저에서 직접 호출할 백엔드 주소. 백엔드를 다른 호스트/포트에 노출한다면
# docker-compose.yml 의 build.args 에서 바꿔 준다.
ARG VITE_API_BASE=http://localhost:8000
ENV VITE_API_BASE=${VITE_API_BASE}

# 그래프 콘솔은 빌드 변형이다: `neo4j`(기본)면 Neo4j Browser 를, `ontological`이면
# ontological-db 포털을 끼운다. docker-compose.ontological.yml 이 후자로 빌드한다.
ARG VITE_GRAPH_CONSOLE=neo4j
ENV VITE_GRAPH_CONSOLE=${VITE_GRAPH_CONSOLE}
ARG VITE_PORTAL_URL=http://localhost:7474
ENV VITE_PORTAL_URL=${VITE_PORTAL_URL}
ARG VITE_PORTAL_GRAPH=ontology
ENV VITE_PORTAL_GRAPH=${VITE_PORTAL_GRAPH}

RUN npm run build

FROM nginx:alpine

COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
