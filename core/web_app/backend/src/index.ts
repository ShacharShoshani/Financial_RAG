import { createApp } from "./app.js";
import { loadConfig } from "./config.js";
import { warmUpEmbedder } from "./services/embedder.js";

const config = loadConfig();
const app = createApp(config);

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
