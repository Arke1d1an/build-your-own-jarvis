# Tools to remaster the Ubuntu ISO (no root needed on the build host)
FROM ubuntu:26.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      xorriso squashfs-tools zstd python3 rsync ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*
