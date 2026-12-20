/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  basePath: process.env.NEXT_PUBLIC_BASE_PATH || "",
  // The shared schema package ships TypeScript source, so Next compiles it.
  transpilePackages: ["@agentforge/shared-schema"],
};

export default nextConfig;
