FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    python3 git libcurl4t64 libssl3t64 && rm -rf /var/lib/apt/lists/*
COPY base lean /opt/
COPY modules/ /opt/
RUN mkdir /work && chown 65534:65534 /work
USER 65534:65534
WORKDIR /work
ENTRYPOINT ["python3", "-I", "/opt/study/worker.py"]
