# 前端（Next.js）：构建后用 next start 运行
FROM node:22-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# 浏览器直接访问 API，所以是「浏览器能访问到的地址」（构建时写进页面里）
ARG NEXT_PUBLIC_API_URL=http://localhost:8080
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-slim
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /web ./
RUN npm prune --omit=dev
EXPOSE 3000
CMD ["npx", "next", "start", "-p", "3000"]
