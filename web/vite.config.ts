import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Nothing may be built into the page itself: the server only allows scripts and styles from files.
export default defineConfig({ plugins: [react()], build: { assetsInlineLimit: 0, modulePreload: { polyfill: false } } });
