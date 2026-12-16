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

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  console.error(err);
  return "Something went wrong. Try again.";
}

export interface UseChat {
  messages: ChatMessage[];
  /** True while any request is in flight, a new prompt or a re-asked answer. */
  isSending: boolean;
  /** The assistant message being re-asked by `refine`, if any. */
  refiningId: string | null;
  /** Add the prompt to the chat, ask the backend, and append its answer (or the error). */
  send: (prompt: string) => Promise<void>;
  /**
   * Re-ask the question an assistant message answers, searching only the given
   * companies (tickers or names; empty searches every company), and replace
   * that message with the new answer.
   */
  refine: (messageId: string, tickers: string[]) => Promise<void>;
  /** Cancel any request in flight and forget the conversation. */
  clear: () => void;
}

/** The conversation state: submits prompts to the backend and persists every message. */
export function useChat(store: MessageStore = defaultStore): UseChat {
  const [messages, setMessages] = useState<ChatMessage[]>(() => store.load());
  const [isSending, setIsSending] = useState(false);
  const [refiningId, setRefiningId] = useState<string | null>(null);
  // The messages as last committed, so refine can read one without a stale closure.
  const latest = useRef(messages);
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => {
    latest.current = messages;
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
      const { answer, model, sources, companies } = await askBackend(text, {
        signal: controller.signal,
      });
      setMessages((prev) => [
        ...prev,
        createMessage("assistant", answer, { model, sources, companies, question: text }),
      ]);
    } catch (err) {
      if (controller.signal.aborted) return;
      setMessages((prev) => [
        ...prev,
        createMessage("assistant", errorMessage(err), { isError: true, question: text }),
      ]);
    } finally {
      if (inFlight.current === controller) {
        inFlight.current = null;
        setIsSending(false);
      }
    }
  }, []);

  const refine = useCallback(async (messageId: string, tickers: string[]) => {
    const question = latest.current.find((message) => message.id === messageId)?.question;
    if (!question || inFlight.current) return;

    const controller = new AbortController();
    inFlight.current = controller;
    setIsSending(true);
    setRefiningId(messageId);

    // Keep the message's id and place in the chat; replace what it says.
    const replace = (update: Omit<ChatMessage, "id" | "role" | "createdAt" | "question">) =>
      setMessages((prev) =>
        prev.map((message) =>
          message.id === messageId
            ? {
                id: message.id,
                role: message.role,
                question,
                createdAt: new Date().toISOString(),
                ...update,
              }
            : message,
        ),
      );

    try {
      const { answer, model, sources, companies } = await askBackend(question, {
        tickers,
        signal: controller.signal,
      });
      replace({ content: answer, model, sources, companies });
    } catch (err) {
      if (controller.signal.aborted) return;
      // Keep the requested companies as chips, so they can be edited and retried.
      const companies = tickers.map((ticker) => ({ ticker, name: ticker, hasFacts: true }));
      replace({ content: errorMessage(err), isError: true, companies });
    } finally {
      if (inFlight.current === controller) {
        inFlight.current = null;
        setIsSending(false);
        setRefiningId(null);
      }
    }
  }, []);

  const clear = useCallback(() => {
    inFlight.current?.abort();
    inFlight.current = null;
    setIsSending(false);
    setRefiningId(null);
    setMessages([]);
    store.clear();
  }, [store]);

  return { messages, isSending, refiningId, send, refine, clear };
}
