// The messaging module: everything that talks to the backend or stores the
// conversation. Components import from here, never from fetch or localStorage.
export { useChat, type UseChat } from "./useChat";
export { askBackend, ApiError, MAX_PROMPT_CHARS, type AskOptions } from "./api";
export { createLocalStorageMessageStore, type MessageStore } from "./storage";
export type { AskResponse, ChatMessage, MessageRole, SearchedCompany, Source } from "./types";
