import { Router } from "express";
import type { CatalogStore } from "../services/catalog.js";

/**
 * GET /api/sources
 *   response: { "sources": [...], "companies": [...], "records": 1200,
 *               "firstFiled": "2026-07-01", "lastFiled": "2026-12-24" }
 *
 * Describes the stored data: where it comes from, and which companies and
 * filing dates it covers.
 */
export function createSourcesRouter(catalog: CatalogStore): Router {
  const router = Router();

  router.get("/sources", async (_req, res) => {
    res.json(await catalog.get());
  });

  return router;
}
