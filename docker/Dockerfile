FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

ARG SNAPSHOT=20261218T000000Z
ARG QEMU_VERSION=1:10.0.13+ds-0+deb13u1
ARG BINUTILS_VERSION=2.44-3
ARG GCC_VERSION=4:14.2.0-1
ARG LIBC_DEV_VERSION=2.41-12+deb13u6
ARG PYTHON_VERSION=3.13.5-1
ARG PIP_VERSION=25.1.1+dfsg-1
ARG PYTEST_VERSION=8.3.5-2
ARG CAPSTONE_VERSION=5.0.7-1~deb13u1
ARG UTIL_LINUX_VERSION=2.41.5-0+deb13u1

RUN set -eu; \
    rm -f /etc/apt/sources.list.d/debian.sources; \
    printf '%s\n' \
      "deb http://snapshot.debian.org/archive/debian/${SNAPSHOT} trixie main" \
      "deb http://snapshot.debian.org/archive/debian/${SNAPSHOT} trixie-updates main" \
      "deb http://snapshot.debian.org/archive/debian-security/${SNAPSHOT} trixie-security main" \
      > /etc/apt/sources.list; \
    apt-get -o Acquire::Check-Valid-Until=false -o Acquire::Retries=5 update; \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
      "qemu-user=${QEMU_VERSION}" \
      "qemu-user-static=${QEMU_VERSION}" \
      "binutils=${BINUTILS_VERSION}" \
      "gcc=${GCC_VERSION}" \
      "libc6-dev=${LIBC_DEV_VERSION}" \
      "python3=${PYTHON_VERSION}" \
      "python3-pip=${PIP_VERSION}" \
      "python3-pytest=${PYTEST_VERSION}" \
      "python3-capstone=${CAPSTONE_VERSION}" \
      "util-linux=${UTIL_LINUX_VERSION}"; \
    rm -rf /var/lib/apt/lists/*

ENV QEMU_CPU=cortex-a72 \
    PYTHONHASHSEED=0 \
    PYTHONDONTWRITEBYTECODE=1 \
    LC_ALL=C \
    TZ=UTC \
    HOME=/tmp

WORKDIR /work
CMD ["bash"]
