FROM node:24-bookworm
RUN npm install --global --ignore-scripts --no-audit --no-fund @earendil-works/pi-coding-agent@1.10.0 && pi --version
WORKDIR /app
RUN printf '41\n' > value.txt
