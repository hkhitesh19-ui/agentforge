# Development image for local docker compose. Production web builds go to Vercel.
FROM node:22-alpine

WORKDIR /app

# Workspace manifests must exist before `npm ci` can link the workspace.
COPY package.json package-lock.json /app/
COPY apps/web/package.json /app/apps/web/package.json
COPY packages/shared-schema/package.json /app/packages/shared-schema/package.json
RUN npm ci

COPY . .

EXPOSE 3000
CMD ["npm", "run", "dev", "--workspace", "@agentforge/web"]
