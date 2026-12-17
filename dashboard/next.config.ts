import type { NextConfig } from "next";

// Every dashboard page is per-user (it reads the session cookie), so the app
// uses plain dynamic rendering instead of cacheComponents/partialPrefetching.
const nextConfig: NextConfig = {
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
