import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` proxies the API, WebSocket and stream to a running `docker compose` stack.
const target = process.env.RADIO_URL ?? "http://localhost:8080";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": target,
      "/stream": target,
      "/ws": { target: target.replace(/^http/, "ws"), ws: true },
    },
  },
});
