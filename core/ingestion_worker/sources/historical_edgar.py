import json
import shutil
import zipfile
from time import perf_counter
from pydantic import HttpUrl
import requests
from pathlib import Path
from datetime import date, datetime, timezone
from typing import List, Dict, Any, Optional

from tqdm import tqdm

from sources.base import BaseFetcher
from schemas.catalog import SourceInfo
from schemas.company import Company
from schemas.dataset_stats import DatasetStats
from schemas.network_transfer import NetworkTransfer
from schemas.document import FinancialDocument

COMPANYFACTS_ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
# Maps every listed company's CIK to its ticker(s). Company Facts files hold no ticker.
COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

# Taxonomies that hold financial statement data. 'dei' (cover-page details),
# 'ffd' (filing fees) and 'ecd' (executive compensation) are skipped: they are
# rarely useful for financial Q&A and add noise to retrieval.
FINANCIAL_TAXONOMIES = {"us-gaap", "ifrs-full"}

# Average days per month, used to turn a reporting period into a length in months.
DAYS_PER_MONTH = 30.44


class HistoricalEdgarFetcher(BaseFetcher):
    """
    Downloads, extracts, and parses the SEC EDGAR bulk historical dataset (companyfacts.zip).
    Designed to run once to bootstrap the local vector database.
    """

    info = SourceInfo(
        id="edgar_company_facts",
        name="SEC EDGAR Company Facts",
        # The SEC's page about this data, rather than the 1 GB archive itself.
        url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
        description=(
            "Financial figures that public companies report to the U.S. Securities and "
            "Exchange Commission, such as revenue, net income and assets, taken from "
            "filings like the annual 10-K and quarterly 10-Q reports."
        ),
    )

    def __init__(
        self,
        user_agent: str,
        data_dir: str = ".data/sec_historical",
        filed_since: Optional[date] = None,
    ):
        """
        Args:
            user_agent (str): Mandatory SEC header (e.g., 'MyRAGApp/1.0 (shachar@example.com)').
            data_dir (str): Local directory to store the multi-gigabyte historical data.
            filed_since (Optional[date]): Keep only facts whose latest filing was filed on or
                after this date. None keeps every fact.
        """
        self.user_agent = user_agent
        self.headers = {"User-Agent": self.user_agent}
        self.filed_since = filed_since

        # Setup paths using modern pathlib
        self.data_dir = Path(data_dir)
        self.zip_path = self.data_dir / "companyfacts.zip"
        self.extracted_dir = self.data_dir / "companyfacts"
        self.tickers_path = self.data_dir / "company_tickers.json"
        # Set by prepare_dataset, so the dataset is checked once per run.
        self._dataset_stats: Optional[DatasetStats] = None
        # Every download this fetcher made, to describe the connection afterwards.
        self.transfers: List[NetworkTransfer] = []

    def list_companies(self) -> List[Company]:
        """
        Lists every company that has both a ticker and a Company Facts file, in
        the order of the SEC ticker map.

        The SEC ticker map is downloaded on first use and cached next to the bulk
        dataset. A company with several share classes (e.g. GOOGL and GOOG) is
        listed once, under the first ticker the SEC gives for it. Filers without
        a ticker (funds, private debt issuers) are left out.
        """
        self.prepare_dataset()

        if not self.tickers_path.exists():
            start = perf_counter()
            response = requests.get(COMPANY_TICKERS_URL, headers=self.headers, timeout=60)
            response.raise_for_status()
            self.tickers_path.write_bytes(response.content)
            self._record_transfer(response, len(response.content), perf_counter() - start)

        entries = json.loads(self.tickers_path.read_text(encoding="utf-8")).values()

        companies: Dict[str, Company] = {}
        for entry in entries:
            cik = str(entry["cik_str"])
            ticker = str(entry["ticker"])
            if cik in companies or not ticker:
                continue
            if (self.extracted_dir / f"CIK{cik.zfill(10)}.json").exists():
                companies[cik] = Company(
                    ticker=ticker, cik=cik, name=str(entry.get("title") or ticker)
                )

        return list(companies.values())

    def prepare_dataset(self) -> DatasetStats:
        """
        Makes sure the bulk dataset is extracted on local disk, downloading and
        extracting it if needed, and reports what that took.

        Runs once per fetcher: later calls return the first call's result.
        Downloads go to a '.part' file and extraction to a temporary folder,
        each renamed only once complete, so an interrupted run never leaves a
        partial archive or folder that a later run would mistake for a complete one.
        """
        if self._dataset_stats is not None:
            return self._dataset_stats

        downloaded = extracted = False
        download_seconds = extract_seconds = 0.0

        if self.extracted_dir.is_dir() and any(self.extracted_dir.iterdir()):
            print("  Historical data already extracted. Skipping download.")
        else:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            if not self.zip_path.exists():
                start = perf_counter()
                self._download_archive()
                download_seconds = perf_counter() - start
                downloaded = True

            start = perf_counter()
            self._extract_archive()
            extract_seconds = perf_counter() - start
            extracted = True

        files = [f for f in self.extracted_dir.iterdir() if f.is_file()]
        self._dataset_stats = DatasetStats(
            downloaded=downloaded,
            extracted=extracted,
            archive_bytes=self.zip_path.stat().st_size if self.zip_path.exists() else None,
            download_seconds=download_seconds,
            extract_seconds=extract_seconds,
            extracted_bytes=sum(f.stat().st_size for f in files),
            extracted_files=len(files),
        )
        return self._dataset_stats

    def _download_archive(self) -> None:
        """Downloads companyfacts.zip with a progress bar, via a '.part' file."""
        print("  Downloading the SEC bulk dataset (~1.3 GB). This may take a while...")
        part_path = self.zip_path.with_name(self.zip_path.name + ".part")
        received = 0
        start = perf_counter()

        with requests.get(COMPANYFACTS_ZIP_URL, headers=self.headers, stream=True) as response:
            response.raise_for_status()
            total_size = int(response.headers.get("content-length", 0))

            with (
                open(part_path, "wb") as f,
                tqdm(
                    desc="Downloading companyfacts.zip",
                    total=total_size,
                    unit="iB",
                    unit_scale=True,
                    unit_divisor=1024,
                ) as progress_bar,
            ):
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:  # filter out keep-alive chunks
                        f.write(chunk)
                        progress_bar.update(len(chunk))
                        received += len(chunk)

            self._record_transfer(response, received, perf_counter() - start)

        part_path.replace(self.zip_path)
        print("  ✅ Download complete.")

    def _record_transfer(self, response: requests.Response, num_bytes: int, seconds: float) -> None:
        self.transfers.append(
            NetworkTransfer(
                url=response.url,
                num_bytes=num_bytes,
                seconds=seconds,
                latency_seconds=response.elapsed.total_seconds(),
            )
        )

    def _extract_archive(self) -> None:
        """Extracts companyfacts.zip with a progress bar, via a temporary folder."""
        partial_dir = self.extracted_dir.with_name(self.extracted_dir.name + ".partial")
        # Left over from an interrupted extraction; it is always safe to redo.
        shutil.rmtree(partial_dir, ignore_errors=True)

        with zipfile.ZipFile(self.zip_path, "r") as zip_ref:
            members = zip_ref.infolist()
            with tqdm(
                desc="Extracting companyfacts.zip",
                total=sum(m.file_size for m in members),
                unit="iB",
                unit_scale=True,
                unit_divisor=1024,
            ) as progress_bar:
                for member in members:
                    zip_ref.extract(member, partial_dir)
                    progress_bar.update(member.file_size)

        # An empty folder here (from an older, interrupted run) is replaced.
        if self.extracted_dir.is_dir() and not any(self.extracted_dir.iterdir()):
            self.extracted_dir.rmdir()
        partial_dir.rename(self.extracted_dir)
        print("  ✅ Extraction complete.")

    @staticmethod
    def _parse_filed_date(filed: Optional[str]) -> datetime:
        """
        Converts the 'filed' date of an EDGAR fact (YYYY-MM-DD) to a UTC datetime.
        Falls back to the current time if the date is missing or malformed.
        """
        if filed:
            try:
                return datetime.strptime(filed, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    @staticmethod
    def _describe_period(start: Optional[str], end: str) -> str:
        """
        Describes the time a fact covers, in words the retriever and LLM can use.

        Instant facts (no 'start', e.g. Assets) are measured on one date. Duration
        facts (e.g. Revenues) cover a period, whose length tells a quarter apart
        from a year-to-date value that ends on the same date.

        Examples:
            (None, '2024-09-28')         -> 'as of 2024-09-28'
            ('2023-10-01', '2024-09-28') -> 'for the fiscal year from 2023-10-01 to 2024-09-28'
            ('2023-10-01', '2023-12-30') -> 'for the quarter from 2023-10-01 to 2023-12-30'
            ('2023-10-01', '2024-06-29') -> 'for the 9-month period from 2023-10-01 to 2024-06-29'
        """
        if not start:
            return f"as of {end}"

        try:
            days = (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days
        except ValueError:
            return f"for the period from {start} to {end}"

        months = round(days / DAYS_PER_MONTH)
        if months == 12:
            span = "fiscal year"
        elif months == 3:
            span = "quarter"
        elif months >= 1:
            span = f"{months}-month period"
        else:
            span = "period"
        return f"for the {span} from {start} to {end}"

    @staticmethod
    def _filed_on_or_after(fact: Dict[str, Any], filed_since: Optional[date]) -> bool:
        """
        Whether the fact's filing date is on or after `filed_since`. Every fact
        passes when `filed_since` is None; a fact without a valid date never does.
        """
        if filed_since is None:
            return True
        try:
            return datetime.strptime(fact.get("filed", ""), "%Y-%m-%d").date() >= filed_since
        except ValueError:
            return False

    @staticmethod
    def _latest_filing_per_period(facts_array: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Keeps one fact per reporting period (start + end), taken from the most
        recent filing.

        Each new 10-K and 10-Q repeats earlier periods as comparatives, and
        amendments restate them, so the same period is reported many times. The
        latest filing holds the current (possibly restated) value.
        """
        latest: Dict[tuple, Dict[str, Any]] = {}
        for fact in facts_array:
            if fact.get("val") is None or not fact.get("end"):
                continue  # Skip incomplete data points
            period = (fact.get("start", ""), fact["end"])
            # Ties on 'filed' fall back to the accession number so the choice is stable.
            rank = (fact.get("filed", ""), fact.get("accn", ""))
            current = latest.get(period)
            if current is None or rank > (current.get("filed", ""), current.get("accn", "")):
                latest[period] = fact
        return list(latest.values())

    @staticmethod
    def _convert_edgar_json_to_text(
        raw_json: Dict[str, Any], ticker: str, filed_since: Optional[date] = None
    ) -> List[FinancialDocument]:
        """
        Parses a raw SEC EDGAR companyfacts JSON object and turns every distinct
        financial fact into its own FinancialDocument holding a single
        human-readable sentence, e.g.:

            Apple Inc. (AAPL) reported Revenues of 391,035,000,000 USD for the
            fiscal year from 2023-10-01 to 2024-09-28.

        Only financial taxonomies are included, and each concept + unit + period
        is kept once, with the value from its most recent filing. With
        `filed_since`, a fact is kept only if that most recent filing was filed
        on or after the date. This includes earlier periods that a recent filing
        repeats as comparatives, since those values were (re)reported recently.

        Args:
            raw_json (Dict[str, Any]): The companyfacts JSON for a single company.
            ticker (str): The stock ticker (e.g., 'AAPL').
            filed_since (Optional[date]): Earliest filing date to keep. None keeps all.

        Returns:
            List[FinancialDocument]: One document per distinct fact.
        """
        entity_name = raw_json.get("entityName") or "The company"
        facts_data = raw_json.get("facts", {})

        documents: List[FinancialDocument] = []

        for taxonomy, concepts in facts_data.items():
            if taxonomy not in FINANCIAL_TAXONOMIES:
                continue

            # Each financial concept (e.g., 'Revenues')
            for concept_key, concept_info in concepts.items():
                # Some concepts have an empty label; fall back to the concept name.
                label = concept_info.get("label") or concept_key
                description = (concept_info.get("description") or "").strip()

                # Each measurement unit (e.g., 'USD', 'shares')
                for unit, facts_array in concept_info.get("units", {}).items():
                    for fact in HistoricalEdgarFetcher._latest_filing_per_period(facts_array):
                        if not HistoricalEdgarFetcher._filed_on_or_after(fact, filed_since):
                            continue

                        val = fact["val"]
                        start_date = fact.get("start", "")
                        end_date = fact["end"]

                        # Format numbers nicely (e.g., 895816758 -> 895,816,758)
                        formatted_val = f"{val:,}" if isinstance(val, (int, float)) else str(val)
                        period = HistoricalEdgarFetcher._describe_period(start_date, end_date)

                        content = (
                            f"{entity_name} ({ticker}) reported {label} of "
                            f"{formatted_val} {unit} {period}."
                        )

                        # A fact is identified by its concept, unit and reporting
                        # period. Label + end date alone is not unique: a 10-Q reports
                        # both a 3-month and a year-to-date value ending on the same
                        # date. The filing is left out on purpose, so a restatement
                        # replaces the earlier value instead of adding a duplicate.
                        document_id = ":".join(
                            [
                                "edgar",
                                ticker,
                                taxonomy,
                                concept_key,
                                unit,
                                start_date,
                                end_date,
                            ]
                        )

                        documents.append(
                            FinancialDocument(
                                document_id=document_id,
                                title=f"{ticker} {label} {period}",
                                content=content,
                                description=description,
                                ticker_symbol=ticker,
                                document_type="historical_company_facts",
                                publish_date=HistoricalEdgarFetcher._parse_filed_date(
                                    fact.get("filed")
                                ),
                                publisher="SEC EDGAR",
                                source_url=HttpUrl(COMPANYFACTS_ZIP_URL),
                            )
                        )

        return documents

    def _fetch_raw(self, ticker: str, **kwargs) -> Optional[dict]:
        """
        Reads the raw historical facts JSON for a specific company from the local dataset.

        Args:
            ticker (str): The stock ticker (e.g., 'AAPL').
            **kwargs: Must contain 'cik' (Central Index Key) to find the SEC file.

        Returns:
            Optional[dict]: The parsed JSON, or None if no file exists for the company.
        """
        # Ensure the bulk dataset is ready on disk (checked once per run).
        self.prepare_dataset()

        # The SEC identifies files internally by a 10-digit zero-padded CIK, not the ticker.
        # We expect the pipeline to pass the mapped CIK via kwargs.
        cik = kwargs.get("cik")
        if not cik:
            raise ValueError(f"A CIK must be provided to fetch EDGAR data for {ticker}.")

        padded_cik = str(cik).zfill(10)
        file_name = f"CIK{padded_cik}.json"
        file_path = self.extracted_dir / file_name

        if not file_path.exists():
            tqdm.write(f"    ⚠️  {ticker}: no Company Facts file (CIK {padded_cik})")
            return None

        # Read the local JSON file
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _preprocess(
        self, raw_data: Optional[dict], ticker: str, **kwargs
    ) -> List[FinancialDocument]:
        """
        Converts the raw company facts JSON into FinancialDocument instances.

        Args:
            raw_data (Optional[dict]): The JSON returned by `_fetch_raw`, or None if missing.
            ticker (str): The stock ticker (e.g., 'AAPL').
        """
        if raw_data is None:
            return []

        return self._convert_edgar_json_to_text(raw_data, ticker, self.filed_since)
