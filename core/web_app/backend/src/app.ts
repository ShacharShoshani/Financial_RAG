import express, { type Express } from "express";
import type { Config } from "./config.js";
import { applyBaseMiddleware } from "./middleware/base.js";
import { errorHandler, notFoundHandler } from "./middleware/errors.js";
import { createAskRouter } from "./routes/ask.js";
import { createSourcesRouter } from "./routes/sources.js";
import { CatalogStore } from "./services/catalog.js";
import type { CompanyDirectory } from "./services/companyDirectory.js";
import { GeminiClient } from "./services/llm.js";
import { RagService } from "./services/rag.js";
import { VectorStore } from "./services/vectorStore.js";

export function createApp(config: Config, companies: CompanyDirectory): Express {
  const app = express();
  applyBaseMiddleware(app, config);

  const vectorStore = new VectorStore(config.chroma);
  const geminiClient = new GeminiClient(config.gemini);
  const rag = new RagService(vectorStore, geminiClient, companies, {
    topK: config.retrievalTopK,
    topKPerSearch: config.retrievalTopKPerSearch,
    companyLlmFallback: config.companyLlmFallback,
  });

  app.get("/health", (_req, res) => {
    res.json({ status: "ok" });
  });
  app.use("/api", createAskRouter(rag));
  app.use("/api", createSourcesRouter(new CatalogStore(config.chroma)));

  // Registered last so they only see requests no route handled.
  app.use(notFoundHandler);
  app.use(errorHandler);

  return app;
}
