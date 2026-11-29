/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Backend origin, e.g. "http://localhost:3000". Leave unset to use the page's own origin. */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
