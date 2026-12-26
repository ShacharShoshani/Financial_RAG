/** The project's source code. */
export const REPO_URL = "https://github.com/ShacharShoshani/Financial_RAG";

/** Only link to http(s) URLs, so stored data can't inject a javascript: link. */
export function safeHref(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}
