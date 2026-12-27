import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": new URL("./src", import.meta.url).pathname,
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/mcp": "http://127.0.0.1:8080",
    },
  },
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "react-vendor", test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/, priority: 30 },
            { name: "router-vendor", test: /node_modules[\\/](react-router|react-router-dom)[\\/]/, priority: 20 },
            { name: "query-vendor", test: /node_modules[\\/]@tanstack[\\/]/, priority: 20 },
            { name: "ui-vendor", test: /node_modules[\\/](@base-ui|lucide-react)[\\/]/, priority: 15 },
            { name: "flow-vendor", test: /node_modules[\\/]@xyflow[\\/]/, priority: 15 },
          ],
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
})
