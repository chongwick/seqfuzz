FROM node:22-bookworm-slim AS node
FROM ruby:3.4-slim-bookworm AS ruby
FROM composer:2 AS composer

FROM debian:bookworm-slim

ARG HOST_UID=1000

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        curl \
        git \
        libffi8 \
        libgmp10 \
        libreadline8 \
        libssl3 \
        libyaml-0-2 \
        php8.2-cli \
        php8.2-mbstring \
        php8.2-opcache \
        php8.2-xml \
        procps \
        python3 \
        python3-pytest \
        time \
        unzip \
        zlib1g \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ruby /usr/local /usr/local
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/include/node /usr/local/include/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY --from=composer /usr/bin/composer /usr/local/bin/composer

RUN ldconfig \
    && ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && git config --system --add safe.directory '*' \
    && useradd --non-unique --uid "$HOST_UID" --no-log-init --no-create-home --home-dir /tmp/home --shell /bin/bash seqfuzz \
    && mkdir -p /tmp/home \
    && chmod 1777 /tmp/home

ENV HOME=/tmp/home \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

WORKDIR /work
CMD ["bash"]
