import type { ChatMessage, Source } from "../messaging";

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

export function MessageBubble({ message }: { message: ChatMessage }) {
  const time = new Date(message.createdAt).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  const classes = ["bubble", `bubble--${message.role}`, message.isError ? "bubble--error" : ""]
    .filter(Boolean)
    .join(" ");

  return (
    <article className={classes}>
      <p className="bubble__content">{message.content}</p>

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
