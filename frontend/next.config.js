/** @type {import('next').NextConfig} */
const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";

module.exports = {
  reactStrictMode: true,
  // a cópia de teste (TESTE.bat) compila em outra pasta: não pode atropelar o painel de verdade (.next, porta 3000)
  distDir: process.env.NEXT_DIST_DIR || ".next",
  poweredByHeader: false,
  output: "standalone", // imagem Docker enxuta (só o necessário para rodar)
  // O navegador fala só com o Next; o Next repassa /api/* para o backend (sem CORS, áudio na mesma origem).
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
  async redirects() {
    return [{ source: "/calls", destination: "/ligacoes", permanent: true }];
  },
};
