import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, askBackend } from "./api";
import { createLocalStorageMessageStore, type MessageStore } from "./storage";
import type { ChatMessage, MessageRole } from "./types";

const defaultStore = createLocalStorageMessageStore();

function newId(): string {
  // randomUUID exists only in secure contexts (https or localhost).
  return typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

function createMessage(
  role: MessageRole,
  content: string,
  extra: Partial<ChatMessage> = {},
): ChatMessage {
  return { id: newId(), role, content, createdAt: new Date().toISOString(), ...extra };
}

export interface UseChat {
  messages: ChatMessage[];
  isSending: boolean;
  /** Add the prompt to the chat, ask the backend, and append its answer (or the error). */
  send: (prompt: string) => Promise<void>;
  /** Cancel any request in flight and forget the conversation. */
  clear: () => void;
}

/** The conversation state: submits prompts to the backend and persists every message. */
export function useChat(store: MessageStore = defaultStore): UseChat {
  const [messages, setMessages] = useState<ChatMessage[]>(() => store.load());
  const [isSending, setIsSending] = useState(false);
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => {
    store.save(messages);
  }, [messages, store]);

  // Abort a pending request if the component unmounts.
  useEffect(() => () => inFlight.current?.abort(), []);

  const send = useCallback(async (prompt: string) => {
    const text = prompt.trim();
    if (!text || inFlight.current) return;

    const controller = new AbortController();
    inFlight.current = controller;
    setIsSending(true);
    setMessages((prev) => [...prev, createMessage("user", text)]);

    try {
      const { answer, model, sources } = await askBackend(text, controller.signal);
      setMessages((prev) => [...prev, createMessage("assistant", answer, { model, sources })]);
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = err instanceof ApiError ? err.message : "Something went wrong. Try again.";
      if (!(err instanceof ApiError)) console.error(err);
      setMessages((prev) => [...prev, createMessage("assistant", message, { isError: true })]);
    } finally {
      if (inFlight.current === controller) {
        inFlight.current = null;
        setIsSending(false);
      }
    }
  }, []);

  const clear = useCallback(() => {
    inFlight.current?.abort();
    inFlight.current = null;
    setIsSending(false);
    setMessages([]);
    store.clear();
  }, [store]);

  return { messages, isSending, send, clear };
}
