import type { ChatMessage } from "./types";

/**
 * Where the conversation is kept between page loads. The chat only depends on
 * this interface, so the browser store below can later be replaced by one that
 * saves to the backend.
 */
export interface MessageStore {
  load(): ChatMessage[];
  save(messages: ChatMessage[]): void;
  clear(): void;
}

// Bump the version if ChatMessage changes shape, so old data is ignored rather than misread.
const STORAGE_KEY = "financial-rag:chat:v1";

function isChatMessage(value: unknown): value is ChatMessage {
  return (
    typeof value === "object" &&
    value !== null &&
    "id" in value &&
    typeof value.id === "string" &&
    "role" in value &&
    (value.role === "user" || value.role === "assistant") &&
    "content" in value &&
    typeof value.content === "string" &&
    "createdAt" in value &&
    typeof value.createdAt === "string"
  );
}

/**
 * Keeps the conversation in the browser's localStorage. Storage can be
 * unavailable (private windows, blocked site data) or full, so every access is
 * guarded and failure just means the chat isn't remembered.
 */
export function createLocalStorageMessageStore(key: string = STORAGE_KEY): MessageStore {
  return {
    load() {
      try {
        const raw = window.localStorage.getItem(key);
        if (!raw) return [];
        const parsed: unknown = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed.filter(isChatMessage) : [];
      } catch {
        return [];
      }
    },
    save(messages) {
      try {
        window.localStorage.setItem(key, JSON.stringify(messages));
      } catch (err) {
        console.warn("Could not save the chat to localStorage", err);
      }
    },
    clear() {
      try {
        window.localStorage.removeItem(key);
      } catch {
        // Nothing stored, or storage is unavailable.
      }
    },
  };
}
