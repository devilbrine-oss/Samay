/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: { unoptimized: true },
  // Lint is gated by `npm run lint`; keep `next build` deterministic.
  eslint: { ignoreDuringBuilds: true },
  webpack: (config) => {
    // plotly dist references `self` in some builds; harmless in browser bundle.
    return config;
  },
};

export default nextConfig;
