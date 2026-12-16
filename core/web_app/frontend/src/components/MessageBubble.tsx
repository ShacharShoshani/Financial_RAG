import type { ChatMessage, Source } from "../messaging";
import { CompanyChips } from "./CompanyChips";

/** Only link to http(s) URLs, so stored data can't inject a javascript: link. */
function safeHref(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function SourceItem({ source }: { source: Source }) {
  const href = safeHref(source.sourceUrl);
  const label = [source.ticker, source.title].filter(Boolean).join(" · ") || "Untitled excerpt";
  return (
    <li className="source">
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

export function MessageBubble({ message, busy, refining, onRefine }: MessageBubbleProps) {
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
      <p className="bubble__content">{refining ? "Searching again…" : message.content}</p>

      {message.sources && message.sources.length > 0 && (
        <details className="sources">
          <summary>
            {message.sources.length} source{message.sources.length === 1 ? "" : "s"}
          </summary>
          <ol>
            {message.sources.map((source) => (
              <SourceItem key={source.rank} source={source} />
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
