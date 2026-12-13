# Development image running the Vite dev server. Phase 10.1 adds the production one.
FROM node:24-slim

# Run as a normal user. It owns /app so Compose Watch can update files there.
RUN mkdir /app && chown node:node /app
USER node
WORKDIR /app

# Dependencies first: Docker reuses this slow layer until the lockfile changes.
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

# 0.0.0.0 accepts connections from outside the container, not only from inside it.
CMD ["node_modules/.bin/vite", "--host", "0.0.0.0"]
