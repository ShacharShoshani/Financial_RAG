/** An excerpt the answer may cite, numbered to match its [n] citations. Mirrors the backend's `Source`. */
export interface Source {
  rank: number;
  ticker: string | null;
  title: string | null;
  text: string;
  distance: number;
  sourceUrl: string | null;
}

/** A company the search was limited to. Mirrors the backend's `SearchedCompany`. */
export interface SearchedCompany {
  /** The ticker the company's facts are stored under. */
  ticker: string;
  name: string;
  /** False when the collection holds no facts for the company. */
  hasFacts: boolean;
}

/** Body of a successful `POST /api/ask` response. Mirrors the backend's `Answer`. */
export interface AskResponse {
  answer: string;
  model: string;
  sources: Source[];
  /** The companies the search was limited to; empty when it searched every company. */
  companies: SearchedCompany[];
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
  /** On an assistant message: the question it answers, so it can be re-asked with other companies. */
  question?: string;
  /** On an assistant message: the companies its search was limited to. */
  companies?: SearchedCompany[];
}
