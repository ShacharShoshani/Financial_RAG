import { useEffect, useRef } from "react";
import type { UseChat } from "../messaging";
import { Composer } from "./Composer";
import { REPO_URL } from "./links";
import { MessageBubble } from "./MessageBubble";

export function ChatPage({ chat }: { chat: UseChat }) {
  const { messages, isSending, refiningId, send, refine, clear } = chat;
  const endRef = useRef<HTMLDivElement>(null);

  // Keep the newest message in view.
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, isSending]);

  return (
    <div className="chat">
      <header className="chat__header">
        <div>
          <h1>Financial RAG</h1>
          <p>
            Ask about public companies' financials. Answers cite SEC EDGAR filings.{" "}
            <a href={REPO_URL} target="_blank" rel="noreferrer">
              Source code on GitHub
            </a>
          </p>
        </div>
        <div className="chat__actions">
          <a className="button button--ghost" href="#/sources">
            Data sources
          </a>
          <button
            type="button"
            className="button button--ghost"
            onClick={clear}
            disabled={messages.length === 0 && !isSending}
          >
            Clear chat
          </button>
        </div>
      </header>

      <main className="chat__messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="chat__empty">
            <p>No messages yet.</p>
            <p>Try: “What was Apple's revenue in fiscal 2025?”</p>
          </div>
        )}
        {messages.map((message) => (
          <MessageBubble
            key={message.id}
            message={message}
            busy={isSending}
            refining={message.id === refiningId}
            onRefine={(id, tickers) => void refine(id, tickers)}
          />
        ))}
        {isSending && refiningId === null && (
          <div
            className="bubble bubble--assistant bubble--pending"
            aria-label="Waiting for the answer"
          >
            <span className="dot" />
            <span className="dot" />
            <span className="dot" />
          </div>
        )}
        <div ref={endRef} />
      </main>

      <Composer onSend={send} disabled={isSending} />
    </div>
  );
}
