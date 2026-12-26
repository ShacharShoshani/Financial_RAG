import { useEffect, useMemo, useState } from "react";
import { ApiError, fetchCatalog, type Catalog, type CoveredCompany } from "../messaging";
import { safeHref } from "./links";

/** Rows shown at first, and added by each "Show more": thousands at once would be slow. */
const PAGE_SIZE = 100;

const numberFormat = new Intl.NumberFormat("en-US");
// Filing dates carry no time, so format them in UTC to keep the day from shifting.
const dateFormat = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeZone: "UTC" });

function formatDate(isoDate: string): string {
  const date = new Date(isoDate);
  return Number.isNaN(date.getTime()) ? isoDate : dateFormat.format(date);
}

function matches(company: CoveredCompany, query: string): boolean {
  return (
    company.name.toLowerCase().includes(query) || company.ticker.toLowerCase().startsWith(query)
  );
}

type SortKey = "ticker" | "name" | "filed" | "records";

interface Sort {
  key: SortKey;
  descending: boolean;
}

const collator = new Intl.Collator("en-US", { numeric: true });

const COLUMNS: {
  key: SortKey;
  label: string;
  compare: (a: CoveredCompany, b: CoveredCompany) => number;
  /** Start with the newest or largest, which is what people usually look for. */
  descendingFirst?: boolean;
  className?: string;
}[] = [
  { key: "ticker", label: "Ticker", compare: (a, b) => collator.compare(a.ticker, b.ticker) },
  { key: "name", label: "Company", compare: (a, b) => collator.compare(a.name, b.name) },
  {
    key: "filed",
    label: "Filed",
    // By latest filing, then earliest. ISO dates sort correctly as text.
    compare: (a, b) =>
      collator.compare(a.lastFiled, b.lastFiled) || collator.compare(a.firstFiled, b.firstFiled),
    descendingFirst: true,
  },
  {
    key: "records",
    label: "Records",
    compare: (a, b) => a.records - b.records,
    descendingFirst: true,
    className: "company-table__number",
  },
];

function sortCompanies(companies: CoveredCompany[], { key, descending }: Sort): CoveredCompany[] {
  const compare = COLUMNS.find((column) => column.key === key)?.compare;
  if (!compare) return companies;
  const direction = descending ? -1 : 1;
  // Ties go by name, A to Z, whichever way the column is sorted.
  return companies.toSorted(
    (a, b) => direction * compare(a, b) || collator.compare(a.name, b.name),
  );
}

/** Describes the stored data: its sources, date range and companies. */
export function SourcesPage() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    fetchCatalog(controller.signal)
      .then(setCatalog)
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (!(err instanceof ApiError)) console.error(err);
        setError(err instanceof ApiError ? err.message : "Something went wrong. Try again.");
      });
    return () => controller.abort();
  }, [attempt]);

  return (
    <div className="page">
      <header className="chat__header">
        <div>
          <h1>Data sources</h1>
          <p>Where the answers come from, and what they cover.</p>
        </div>
        <a className="button button--ghost" href="#/">
          Back to chat
        </a>
      </header>

      <main className="page__body">
        {error !== null && (
          <div className="notice notice--error" role="alert">
            <p>{error}</p>
            <button
              type="button"
              className="button button--ghost"
              onClick={() => setAttempt((n) => n + 1)}
            >
              Try again
            </button>
          </div>
        )}
        {error === null && catalog === null && <p className="page__muted">Loading…</p>}
        {catalog !== null && <CatalogView catalog={catalog} />}
      </main>
    </div>
  );
}

function CatalogView({ catalog }: { catalog: Catalog }) {
  const { sources, companies, records, firstFiled, lastFiled } = catalog;
  return (
    <>
      <section>
        <h2>Coverage</h2>
        {firstFiled !== null && lastFiled !== null ? (
          <>
            <p>
              Filings from <strong>{formatDate(firstFiled)}</strong> to{" "}
              <strong>{formatDate(lastFiled)}</strong>
            </p>
            <p className="page__muted">
              {numberFormat.format(records)} records. These are the dates the reports were filed.
              The periods they cover can go back further.
            </p>
          </>
        ) : (
          <p className="page__muted">No records are stored yet.</p>
        )}
      </section>

      <section>
        <h2>Sources</h2>
        <ul className="source-list">
          {sources.map((source) => {
            const href = safeHref(source.url);
            return (
              <li key={source.id} className="source-card">
                {href ? (
                  <a href={href} target="_blank" rel="noreferrer">
                    {source.name}
                  </a>
                ) : (
                  <strong>{source.name}</strong>
                )}
                <p>{source.description}</p>
              </li>
            );
          })}
        </ul>
      </section>

      <CompanyList companies={companies} />
    </>
  );
}

function CompanyList({ companies }: { companies: CoveredCompany[] }) {
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [sort, setSort] = useState<Sort>({ key: "name", descending: false });
  const sorted = useMemo(() => sortCompanies(companies, sort), [companies, sort]);
  const query = search.trim().toLowerCase();
  const found = query ? sorted.filter((company) => matches(company, query)) : sorted;

  return (
    <section>
      <h2>Companies</h2>
      <input
        type="search"
        className="company-search"
        value={search}
        onChange={(event) => {
          setSearch(event.target.value);
          setLimit(PAGE_SIZE);
        }}
        placeholder="Search by name or ticker"
        aria-label="Search companies by name or ticker"
      />
      <p className="page__muted" role="status">
        {query
          ? `${numberFormat.format(found.length)} of ${numberFormat.format(companies.length)} companies`
          : `${numberFormat.format(companies.length)} companies`}
      </p>

      {found.length > 0 && (
        <div className="company-table">
          <table>
            <thead>
              <tr>
                {COLUMNS.map(({ key, label, descendingFirst = false, className }) => {
                  const active = sort.key === key;
                  return (
                    <th
                      key={key}
                      scope="col"
                      className={className}
                      aria-sort={
                        active ? (sort.descending ? "descending" : "ascending") : undefined
                      }
                    >
                      <button
                        type="button"
                        className="company-table__sort"
                        onClick={() => {
                          setSort({ key, descending: active ? !sort.descending : descendingFirst });
                          setLimit(PAGE_SIZE);
                        }}
                      >
                        {label}
                        <span className="company-table__arrow" aria-hidden="true">
                          {active ? (sort.descending ? "▼" : "▲") : "↕"}
                        </span>
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {found.slice(0, limit).map((company) => (
                <tr key={`${company.sourceId}:${company.ticker}`}>
                  <td>{company.ticker}</td>
                  <td>{company.name}</td>
                  <td>
                    {company.firstFiled === company.lastFiled
                      ? formatDate(company.firstFiled)
                      : `${formatDate(company.firstFiled)} – ${formatDate(company.lastFiled)}`}
                  </td>
                  <td className="company-table__number">{numberFormat.format(company.records)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {found.length > limit && (
        <button
          type="button"
          className="button button--ghost"
          onClick={() => setLimit((n) => n + PAGE_SIZE)}
        >
          Show more
        </button>
      )}
    </section>
  );
}
