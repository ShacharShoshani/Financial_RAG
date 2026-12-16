import { useState, type FormEvent } from "react";
import type { SearchedCompany } from "../messaging";

interface CompanyChipsProps {
  companies: SearchedCompany[];
  /** Disables editing while any request is in flight. */
  disabled: boolean;
  /** Re-ask with this list of tickers or names; empty searches every company. */
  onChange: (tickers: string[]) => void;
}

/** Most companies one answer may be limited to; the backend accepts up to 10. */
const MAX_COMPANIES = 10;

function label(company: SearchedCompany): string {
  return company.name === company.ticker ? company.ticker : `${company.name} (${company.ticker})`;
}

/**
 * The companies an answer's search was limited to, as removable chips, with a
 * field to add another. Changing the list re-asks the question.
 */
export function CompanyChips({ companies, disabled, onChange }: CompanyChipsProps) {
  const [draft, setDraft] = useState("");
  const tickers = companies.map((company) => company.ticker);
  const canAdd = !disabled && draft.trim().length > 0 && companies.length < MAX_COMPANIES;

  function add(event: FormEvent) {
    event.preventDefault();
    if (!canAdd) return;
    onChange([...tickers, draft.trim()]);
    setDraft("");
  }

  return (
    <div className="chips" role="group" aria-label="Companies searched">
      <span className="chips__label">Searching:</span>
      {companies.length === 0 && <span className="chips__all">all companies</span>}
      {companies.map((company) => (
        <span
          key={company.ticker}
          className={`chip${company.hasFacts ? "" : " chip--empty"}`}
          title={company.hasFacts ? undefined : "No facts are stored for this company"}
        >
          {label(company)}
          {!company.hasFacts && <span className="chip__note"> · no data</span>}
          <button
            type="button"
            className="chip__remove"
            aria-label={`Remove ${label(company)}`}
            disabled={disabled}
            onClick={() => onChange(tickers.filter((ticker) => ticker !== company.ticker))}
          >
            ✕
          </button>
        </span>
      ))}
      <form className="chips__add" onSubmit={add}>
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Add ticker or name"
          aria-label="Add a company by ticker or name"
          maxLength={100}
          disabled={disabled || companies.length >= MAX_COMPANIES}
        />
        <button type="submit" className="chip__add" disabled={!canAdd}>
          Add
        </button>
      </form>
    </div>
  );
}
