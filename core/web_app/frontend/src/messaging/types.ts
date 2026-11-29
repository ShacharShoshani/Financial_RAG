/** An excerpt the answer may cite, numbered to match its [n] citations. Mirrors the backend's `Source`. */
export interface Source {
  rank: number;
  ticker: string | null;
  title: string | null;
  text: string;
  distance: number;
  sourceUrl: string | null;
}

/** Body of a successful `POST /api/ask` response. Mirrors the backend's `Answer`. */
export interface AskResponse {
  answer: string;
  model: string;
  sources: Source[];
}

export type MessageRole = "user" | "assistant";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  /** ISO 8601 timestamp. */
  createdAt: string;
  /** Set on an assistant message that reports a failed request instead of an answer. */
  isError?: boolean;
  /** The model that wrote an assistant answer. */
  model?: string;
  sources?: Source[];
}
