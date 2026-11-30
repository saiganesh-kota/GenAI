FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
# Memento needs Node >= 20 (Debian's packaged Node is older), so copy Node 22 from the official image
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && npm install -g @gannonh/memento-mcp@0.3.9
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --timeout 300 --retries 10 --no-cache-dir -r requirements.txt
COPY . .
ENV MEMENTO_CMD=memento-mcp
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
