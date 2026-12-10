import express from "express";
import { createProxyMiddleware } from "http-proxy-middleware";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const apiUrl = new URL(process.env.MEAL_API_URL || "http://127.0.0.1:8000");
if (!['http:', 'https:'].includes(apiUrl.protocol) || apiUrl.username || apiUrl.password) {
  throw new Error("MEAL_API_URL must be an HTTP(S) URL without credentials.");
}

const dist = fileURLToPath(new URL("./frontend/dist/", import.meta.url));
const index = fileURLToPath(new URL("./frontend/dist/index.html", import.meta.url));
if (!existsSync(index)) throw new Error("Run npm run build before starting Express.");

const app = express();
app.disable("x-powered-by");
app.use((_req, res, next) => {
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Referrer-Policy", "no-referrer");
  next();
});
app.use(createProxyMiddleware({
  target: apiUrl.href,
  changeOrigin: true,
  pathFilter: (pathname) => pathname.startsWith("/v1/") || pathname === "/healthz",
  on: {
    error(_error, _request, response) {
      if (response.headersSent) {
        response.end();
        return;
      }
      response.writeHead(503, { "Content-Type": "application/problem+json" });
      response.end(JSON.stringify({
        title: "Nutrition API unavailable",
        status: 503,
        code: "BACKEND_UNAVAILABLE",
        detail: "Start the FastAPI server and try again.",
        retryable: true,
      }));
    },
  },
}));
app.use(express.static(dist));

const host = process.env.MEAL_WEB_HOST || "127.0.0.1";
const port = Number(process.env.PORT || 3000);
app.listen(port, host, () => process.stdout.write(`Meal Analysis is listening at http://${host}:${port}\n`));
