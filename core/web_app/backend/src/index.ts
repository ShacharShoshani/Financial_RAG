import { createApp } from "./app.js";
import { loadConfig } from "./config.js";
import { CompanyDirectory } from "./services/companyDirectory.js";
import { warmUpEmbedder } from "./services/embedder.js";

const config = loadConfig();

// Download SEC's company list in the background: until it loads, questions are
// answered without a company filter, so startup doesn't wait on SEC.
const companies = new CompanyDirectory(config.sec);
companies.startLoading();

const app = createApp(config, companies);

// Load the embedding model before accepting traffic, so the first request
// doesn't wait on a model download.
await warmUpEmbedder();

const server = app.listen(config.port, (err) => {
  if (err) throw err;
  console.log(
    `Backend listening on http://localhost:${config.port} (LLM: ${config.gemini.modelName})`,
  );
});

// `docker stop` and Ctrl+C: stop accepting connections, let in-flight requests
// finish, then exit. Without this, Docker waits 10 seconds and then kills the process.
for (const signal of ["SIGTERM", "SIGINT"] as const) {
  process.once(signal, () => {
    console.log(`${signal} received, shutting down`);
    server.close(() => process.exit(0));
  });
}
