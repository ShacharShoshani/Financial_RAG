import { useState, type FormEvent, type KeyboardEvent } from "react";
import { MAX_PROMPT_CHARS } from "../messaging";

interface ComposerProps {
  onSend: (prompt: string) => void;
  disabled: boolean;
}

export function Composer({ onSend, disabled }: ComposerProps) {
  const [draft, setDraft] = useState("");
  const canSend = !disabled && draft.trim().length > 0;

  function submit() {
    if (!canSend) return;
    onSend(draft);
    setDraft("");
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    submit();
  }

  // Enter sends; Shift+Enter inserts a newline. Ignore Enter while an IME is composing.
  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form className="composer" onSubmit={handleSubmit}>
      <textarea
        className="composer__input"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Ask a question…"
        aria-label="Your question"
        rows={2}
        maxLength={MAX_PROMPT_CHARS}
      />
      <div className="composer__actions">
        <span className="composer__count">
          {draft.length}/{MAX_PROMPT_CHARS}
        </span>
        <button type="submit" className="button" disabled={!canSend}>
          {disabled ? "Waiting…" : "Send"}
        </button>
      </div>
    </form>
  );
}
