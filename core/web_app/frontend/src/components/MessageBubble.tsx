import { useEffect, useRef, useState } from "react";
import type { ChatMessage, Source } from "../messaging";
import { AnswerText } from "./AnswerText";
import { CompanyChips } from "./CompanyChips";
import { safeHref } from "./links";

function SourceItem({
  source,
  id,
  highlighted,
}: {
  source: Source;
  id: string;
  highlighted: boolean;
}) {
  const href = safeHref(source.sourceUrl);
  const label = [source.ticker, source.title].filter(Boolean).join(" · ") || "Untitled excerpt";
  return (
    <li id={id} className={`source${highlighted ? " source--highlighted" : ""}`}>
      <div className="source__head">
        <span className="source__rank">[{source.rank}]</span>
        {href ? (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {label}
          </a>
        ) : (
          <span>{label}</span>
        )}
      </div>
      <p className="source__text">{source.text}</p>
    </li>
  );
}

interface MessageBubbleProps {
  message: ChatMessage;
  /** True while any request is in flight, which locks the company chips. */
  busy: boolean;
  /** True while this message is being re-asked with other companies. */
  refining: boolean;
  onRefine: (messageId: string, tickers: string[]) => void;
}

// How long a source stays highlighted after its citation is clicked.
const HIGHLIGHT_MS = 1600;

export function MessageBubble({ message, busy, refining, onRefine }: MessageBubbleProps) {
  const sourcesRef = useRef<HTMLDetailsElement>(null);
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const sourceId = (rank: number) => `${message.id}-source-${rank}`;

  useEffect(() => {
    if (highlighted === null) return;
    const timer = setTimeout(() => setHighlighted(null), HIGHLIGHT_MS);
    return () => clearTimeout(timer);
  }, [highlighted]);

  // Open the sources list, bring the cited source into view and flash it.
  function showSource(rank: number) {
    if (sourcesRef.current) sourcesRef.current.open = true;
    setHighlighted(rank);
    requestAnimationFrame(() =>
      document
        .getElementById(sourceId(rank))
        ?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
    );
  }

  const time = new Date(message.createdAt).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  const classes = [
    "bubble",
    `bubble--${message.role}`,
    message.isError ? "bubble--error" : "",
    refining ? "bubble--refining" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <article className={classes} aria-busy={refining}>
      {/* Answers saved before company filtering have no question, so they can't be re-asked. */}
      {message.role === "assistant" && message.question !== undefined && (
        <CompanyChips
          companies={Array.isArray(message.companies) ? message.companies : []}
          disabled={busy}
          onChange={(tickers) => onRefine(message.id, tickers)}
        />
      )}
      {refining ? (
        <p className="bubble__content">Searching again…</p>
      ) : message.role === "assistant" && !message.isError ? (
        <AnswerText
          text={message.content}
          sourceCount={message.sources?.length ?? 0}
          onCite={showSource}
        />
      ) : (
        <p className="bubble__content">{message.content}</p>
      )}

      {message.sources && message.sources.length > 0 && (
        <details className="sources" ref={sourcesRef}>
          <summary>
            {message.sources.length} source{message.sources.length === 1 ? "" : "s"}
          </summary>
          <ol>
            {message.sources.map((source) => (
              <SourceItem
                key={source.rank}
                source={source}
                id={sourceId(source.rank)}
                highlighted={source.rank === highlighted}
              />
            ))}
          </ol>
        </details>
      )}

      <footer className="bubble__meta">
        <time dateTime={message.createdAt}>{time}</time>
        {message.model && <span> · {message.model}</span>}
      </footer>
    </article>
  );
}
