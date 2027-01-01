/** @type {import('next').NextConfig} */
// Two ways to build the screens.
//   npm run build            the usual: a small Node server (what Docker and the online version run).
//   npm run build:desktop    plain files in web/out that the API serves itself, so the desktop app needs no
//                            Node server and the screens and the API share one address on the computer.
const desktop = process.env.TMS_DESKTOP === "1";
const nextConfig = {
  reactStrictMode: true,
  output: desktop ? "export" : "standalone",
  env: { NEXT_PUBLIC_DESKTOP: desktop ? "1" : "" },
};
export default nextConfig;
