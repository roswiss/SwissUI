import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { ruiPlugin } from "./server/ruiPlugin.ts";
import { playerPlugin } from "./server/player.ts";

export default defineConfig({
  plugins: [react(), ruiPlugin(), playerPlugin()],
  server: { port: 5178, strictPort: false, host: "127.0.0.1" },
});
