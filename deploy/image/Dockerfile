# syntax=docker/dockerfile:1
#
# The web UI on its own: static files and nginx, which passes the API calls on
# to the Unix socket of the Incus on the same machine. Works next to any Incus,
# also one whose image has no UI (ghcr.io/fivetime/incus:novm).
#
# Whoever gets past this server is root on the machine: Incus trusts everything
# that comes through its socket. On its own it listens on the loopback address
# only, without a login. A file in /etc/incus-ui adds HTTPS on another address,
# where one logs in as root with the password that Cockpit takes; see https.inc.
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

RUN apk add --no-cache nginx nginx-mod-http-js \
    && rm -f /etc/nginx/modules/*.conf

COPY --from=build /build/build/ui /usr/share/incus-ui/ui
COPY deploy/image/login.html /usr/share/incus-ui/login/index.html
COPY deploy/image/nginx.conf deploy/image/api.inc deploy/image/https.inc deploy/image/login.js /etc/nginx/
RUN nginx -e /dev/stderr -t && rm -rf /tmp/nginx*

EXPOSE 8444
STOPSIGNAL SIGQUIT

ENTRYPOINT ["nginx", "-e", "/dev/stderr", "-g", "daemon off;"]
