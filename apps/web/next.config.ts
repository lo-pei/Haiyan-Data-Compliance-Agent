import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // 容器镜像只携带 standalone 产物，见 apps/web/Dockerfile
  output: "standalone",
};

export default nextConfig;
