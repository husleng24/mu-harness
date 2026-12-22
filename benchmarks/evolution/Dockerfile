FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends python3 libcurl4t64 libssl3t64 libsqlite3-0 libpng16-16t64 && rm -rf /var/lib/apt/lists/*
COPY base candidate driver.py cases.json /opt/
WORKDIR /work
USER 65534:65534
