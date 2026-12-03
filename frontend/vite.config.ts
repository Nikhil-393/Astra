import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/node_modules/three/")) return "vendor-three";
          if (id.includes("/node_modules/@react-three/fiber/")) return "vendor-r3f";
        },
      },
    },
  },
  server: {
    port: 5173,
    strictPort: true,
  },
});
