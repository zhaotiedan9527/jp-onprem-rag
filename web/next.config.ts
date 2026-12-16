import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  // 允许同一局域网的其他设备（手机等）用 IP 打开 npm run dev（Next.js 默认只允许 localhost）
  allowedDevOrigins: ["192.168.*.*", "10.*.*.*", "172.*.*.*", "*.local"],
  devIndicators: false, // 去掉左下角的 Next.js 开发角标（出错时仍会显示）；右下角是我们自己的设置按钮
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
