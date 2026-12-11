import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const api = env.VITE_API_TARGET || "http://127.0.0.1:8410";
  return {
    plugins: [react()],
    resolve: { alias: { "@": "/src" } },
    server: { host: true, port: 5190, strictPort: true, proxy: { "/api": { target: api, changeOrigin: false } } },
    build: {
      rollupOptions: {
        output: { manualChunks: { charts: ["recharts"], vendor: ["react", "react-dom", "react-router-dom", "@tanstack/react-query"] } },
      },
    },
  };
});
