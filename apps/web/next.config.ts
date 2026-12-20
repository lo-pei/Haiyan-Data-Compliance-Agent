import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // 容器镜像只携带 standalone 产物，见 apps/web/Dockerfile
  output: "standalone",
  // 开发态隐藏 Next.js DevTools 指示器（左下角圆形 N），避免遮挡深色侧栏的账号区（CR-333）
  devIndicators: false,
};

export default nextConfig;
