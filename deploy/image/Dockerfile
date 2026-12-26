# syntax=docker/dockerfile:1
#
# The web UI on its own: static files and nginx, which passes the API calls on
# to the Unix socket of the Incus on the same machine. Works next to any Incus,
# also one whose image has no UI (ghcr.io/fivetime/incus:novm).
#
# Whoever reaches this server is root on the machine: Incus trusts everything
# that comes through its socket, and there is no login. It listens on the
# loopback address only; see nginx.conf.
#
# Build context must be the repository root, with .git (the UI shows the commit):
#   docker build -f deploy/image/Dockerfile .

# The same base as the Incus image. Bump it only as an explicit release.
ARG ALPINE_IMAGE=alpine:3.24@sha256:28bd5fe8b56d1bd048e5babf5b10710ebe0bae67db86916198a6eec434943f8b

FROM ${ALPINE_IMAGE} AS build

RUN apk add --no-cache git nodejs npm yarn

WORKDIR /build
COPY package.json yarn.lock ./
RUN HUSKY=0 yarn install --frozen-lockfile --network-concurrency 2
COPY . .
RUN git config --global --add safe.directory /build \
    && yarn build \
    && test -s build/ui/index.html \
    && test -d build/ui/assets/icons

FROM ${ALPINE_IMAGE}

RUN apk add --no-cache nginx

COPY --from=build /build/build/ui /usr/share/incus-ui/ui
COPY deploy/image/nginx.conf /etc/nginx/nginx.conf
RUN nginx -e /dev/stderr -t && rm -rf /tmp/nginx*

EXPOSE 8444
STOPSIGNAL SIGQUIT
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8444/1.0"]

ENTRYPOINT ["nginx", "-e", "/dev/stderr", "-g", "daemon off;"]
