import { fileURLToPath } from 'node:url';

const api = process.env.API_URL || 'http://127.0.0.1:8000';
const staticExport = process.env.STATIC_EXPORT === '1';

export default {
  turbopack: { root: fileURLToPath(new URL('.', import.meta.url)) },
  ...(staticExport ? { output: 'export' } : {
  async rewrites() {
    return [{ source: '/api/:path*', destination: `${api}/api/:path*` }];
  },
  }),
};
