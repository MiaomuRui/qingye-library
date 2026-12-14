/** 前端开发与构建配置。 */
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
export default defineConfig(({mode})=>({
  plugins: [vue()],
  optimizeDeps:{include:['echarts/core','echarts/charts','echarts/components','echarts/renderers','element-plus','element-plus/es/components/dialog/style/css','element-plus/es/components/rate/style/css','jsbarcode']},
  server: {
    proxy: {
      "/api": {
        target: mode==='course' ? 'http://127.0.0.1:8018' : "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
}));
