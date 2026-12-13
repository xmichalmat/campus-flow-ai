import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(() => {
  const port = Number(process.env.CAMPUSFLOW_BACKEND_PORT ?? 8000);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Invalid loopback backend port');
  const proxy = { '/api/v1': { target: `http://127.0.0.1:${port}`, changeOrigin: true } };
  return {
    plugins: [react()],
    server: { host: '127.0.0.1', strictPort: true, proxy },
    preview: { host: '127.0.0.1', strictPort: true, proxy },
  };
});
