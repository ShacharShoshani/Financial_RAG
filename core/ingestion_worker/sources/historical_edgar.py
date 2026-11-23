import json
import zipfile
from pydantic import HttpUrl
import requests
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from tqdm import tqdm

from sources.base import BaseFetcher
from schemas.document import FinancialDocument

COMPANYFACTS_ZIP_URL = (
    "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
)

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

    def __init__(self, user_agent: str, data_dir: str = ".data/sec_historical"):
        """
        Args:
            user_agent (str): Mandatory SEC header (e.g., 'MyRAGApp/1.0 (shachar@example.com)').
            data_dir (str): Local directory to store the multi-gigabyte historical data.
        """
        self.user_agent = user_agent
        self.headers = {"User-Agent": self.user_agent}

        # Setup paths using modern pathlib
        self.data_dir = Path(data_dir)
        self.zip_path = self.data_dir / "companyfacts.zip"
        self.extracted_dir = self.data_dir / "companyfacts"

    def _download_and_extract_if_needed(self) -> None:
        """
        Ensures the data exists locally. Downloads and extracts it if missing,
        with a visual progress bar.
        """
        if self.extracted_dir.exists() and any(self.extracted_dir.iterdir()):
            print("Historical data already extracted. Skipping download.")
            return

        self.data_dir.mkdir(parents=True, exist_ok=True)

        if not self.zip_path.exists():
            print(
                "Downloading historical SEC bulk data (~1GB compressed). This may take a while..."
            )
            with requests.get(COMPANYFACTS_ZIP_URL, headers=self.headers, stream=True) as response:
                response.raise_for_status()

                # Get the total file size from the headers to calculate the percentage
                total_size = int(response.headers.get("content-length", 0))

                # Configure the tqdm progress bar
                with open(self.zip_path, "wb") as f, tqdm(
                    desc="Downloading companyfacts.zip",
                    total=total_size,
                    unit="iB",
                    unit_scale=True,
                    unit_divisor=1024,
                ) as progress_bar:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:  # filter out keep-alive new chunks
                            f.write(chunk)
                            progress_bar.update(
                                len(chunk)
                            )  # Update the bar by the chunk size
            print("Download complete.")

        print("Extracting JSON files (this process does not use tqdm, please wait)...")
        self.extracted_dir.mkdir(exist_ok=True)
        with zipfile.ZipFile(self.zip_path, "r") as zip_ref:
            zip_ref.extractall(self.extracted_dir)
        print("Extraction complete.")

    @staticmethod
    def _parse_filed_date(filed: Optional[str]) -> datetime:
        """
        Converts the 'filed' date of an EDGAR fact (YYYY-MM-DD) to a UTC datetime.
        Falls back to the current time if the date is missing or malformed.
        """
        if filed:
            try:
                return datetime.strptime(filed, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                )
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
            days = (
                datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")
            ).days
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
        raw_json: Dict[str, Any], ticker: str
    ) -> List[FinancialDocument]:
        """
        Parses a raw SEC EDGAR companyfacts JSON object and turns every distinct
        financial fact into its own FinancialDocument holding a single
        human-readable sentence, e.g.:

            Apple Inc. (AAPL) reported Revenues of 391,035,000,000 USD for the
            fiscal year from 2023-10-01 to 2024-09-28.

        Only financial taxonomies are included, and each concept + unit + period
        is kept once, with the value from its most recent filing.

        Args:
            raw_json (Dict[str, Any]): The companyfacts JSON for a single company.
            ticker (str): The stock ticker (e.g., 'AAPL').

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
                        document_id = ":".join([
                            "edgar",
                            ticker,
                            taxonomy,
                            concept_key,
                            unit,
                            start_date,
                            end_date,
                        ])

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
        # Ensure the bulk dataset is ready on disk
        self._download_and_extract_if_needed()

        # The SEC identifies files internally by a 10-digit zero-padded CIK, not the ticker.
        # We expect the pipeline to pass the mapped CIK via kwargs.
        cik = kwargs.get("cik")
        if not cik:
            raise ValueError(
                f"A CIK must be provided to fetch EDGAR data for {ticker}."
            )

        padded_cik = str(cik).zfill(10)
        file_name = f"CIK{padded_cik}.json"
        file_path = self.extracted_dir / file_name

        if not file_path.exists():
            print(
                f"Warning: No historical file found for {ticker} (CIK: {padded_cik})."
            )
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

        return self._convert_edgar_json_to_text(raw_data, ticker)
