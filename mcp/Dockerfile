FROM node:20-alpine
WORKDIR /app
COPY package.json ./
RUN npm install --omit=dev --no-audit --no-fund
COPY server.js tools.js db.js dbTools.js ./
EXPOSE 9090
CMD ["node", "server.js"]
