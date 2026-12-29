# Analysis image. Everything is downloaded here, at build time, so that audits can run offline.
FROM ghcr.io/foundry-rs/foundry:v1.8.1@sha256:0c00cb0bda1ab1b91c9a6bf60f4c76c09c1a8870824b6d4718afbabacf6f9a17 AS foundry
FROM node:22-bookworm-slim AS node
WORKDIR /opt/oz
RUN npm init -y >/dev/null \
    && npm install --ignore-scripts --no-audit --no-fund @openzeppelin/upgrades-core@1.48.0

FROM python:3.12-slim-trixie
ENV HOME=/opt/home FOUNDRY_DISABLE_NIGHTLY_WARNING=1
COPY --from=foundry /usr/local/bin/forge /usr/local/bin/forge
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /opt/oz /opt/oz
RUN pip install --no-cache-dir slither-analyzer==0.11.6 crytic-compile==0.4.2
ARG SOLC_VERSIONS="0.8.20 0.8.21 0.8.22 0.8.23 0.8.24 0.8.25 0.8.26 0.8.27 0.8.28 0.8.29 0.8.30 0.8.31 0.8.32 0.8.33 0.8.34 0.8.35"
RUN set -eu; mkdir -p /opt/home /tmp/warm/src; cd /tmp/warm; \
    printf '[profile.default]\n' > foundry.toml; \
    printf '// SPDX-License-Identifier: MIT\npragma solidity >=0.8.0;\ncontract Warm {}\n' > src/Warm.sol; \
    for version in $SOLC_VERSIONS; do forge build --force --use "$version"; done; \
    rm -rf /tmp/warm; mkdir -p /opt/home/.solc-select/artifacts; chmod -R a+rX /opt/home
WORKDIR /work
