"""Timestamped CSV, JSON and dependency-free XLSX exports."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Config
from .store import Store
from .xlsx import cell_text, xlsx_bytes

EXPORT_COLUMNS = (
    "record_id",
    "name",
    "website",
    "platform",
    "employee_count",
    "employee_min",
    "employee_max",
    "size_status",
    "size_match",
    "industry",
    "niche",
    "description",
    "wellfound_url",
    "job_urls",
    "location",
    "source_name",
    "source_url",
    "source_id",
    "discovered_at",
    "last_checked_at",
    "status",
    "validation_status",
    "completeness",
    "duplicate_of",
    "notes",
    "website_status",
    "website_evidence",
    "website_checked_at",
    "website_final_url",
    "member_count_exact",
    "lead_status",
    "retry_count",
    "last_run_id",
    "discovered_run_id",
)


#: The compact sheet: exactly what a startup shortlist needs.
SHEET_COLUMNS = ("name", "website", "platform", "members")
SHEET_HEADERS = {
    "name": "Startup Name",
    "website": "Website",
    "platform": "Platform",
    "members": "Members",
}

#: The consistent report schema used by Excel, CSV and JSON.
REPORT_COLUMNS = (
    "name",
    "website",
    "employee_range",
    "member_count_exact",
    "wellfound_url",
    "website_status",
    "discovered_at",
    "last_checked_at",
    "website_evidence",
    "lead_status",
)
REPORT_HEADERS = {
    "name": "Startup Name",
    "website": "Official Website",
    "employee_range": "Employee Range",
    "member_count_exact": "Exact Member Count",
    "wellfound_url": "Wellfound Profile URL",
    "website_status": "Website Verification Status",
    "discovered_at": "Discovery Date",
    "last_checked_at": "Last Checked",
    "website_evidence": "Source of Website Evidence",
    "lead_status": "Processing Status",
}
REPORT_WIDTHS: dict[str, float] = {
    "name": 34,
    "website": 34,
    "employee_range": 16,
    "member_count_exact": 16,
    "wellfound_url": 44,
    "website_status": 22,
    "discovered_at": 22,
    "last_checked_at": 22,
    "website_evidence": 46,
    "lead_status": 18,
}
REPORT_LINK_COLUMNS = ("website", "wellfound_url")

#: Run history / statistics report.
RUN_COLUMNS = (
    "job_id",
    "started_at",
    "finished_at",
    "status",
    "mode",
    "inspected",
    "eligible",
    "rejected",
    "duplicates_skipped",
    "websites_verified",
    "incomplete",
    "errors",
    "retries",
    "new_verified",
    "note",
)
RUN_HEADERS = {
    "job_id": "Run ID",
    "started_at": "Started",
    "finished_at": "Finished",
    "status": "Status",
    "mode": "Mode",
    "inspected": "Inspected",
    "eligible": "Eligible",
    "rejected": "Rejected by size",
    "duplicates_skipped": "Duplicates skipped",
    "websites_verified": "Websites verified",
    "incomplete": "Incomplete",
    "errors": "Errors",
    "retries": "Retries",
    "new_verified": "New verified leads",
    "note": "Note",
}
RUN_WIDTHS: dict[str, float] = {
    "job_id": 26,
    "started_at": 22,
    "finished_at": 22,
    "status": 14,
    "mode": 26,
    "inspected": 11,
    "eligible": 11,
    "rejected": 16,
    "duplicates_skipped": 18,
    "websites_verified": 18,
    "incomplete": 12,
    "errors": 10,
    "retries": 10,
    "new_verified": 18,
    "note": 50,
}

#: Report scopes offered in the Telegram download menu.
REPORT_SCOPES = ("latest", "verified", "incomplete", "runs", "all")
REPORT_SCOPE_LABELS = {
    "latest": "New verified leads (latest run)",
    "verified": "All verified leads (master)",
    "incomplete": "Incomplete leads",
    "runs": "Run history and statistics",
    "all": "All data so far",
}


class EmptyReportError(ValueError):
    """The report would be empty - nothing is written."""


@dataclass(slots=True)
class ExportResult:
    kind: str
    path: Path
    row_count: int
    scope: str = ""
    run_id: str = ""


class ExportService:
    def __init__(self, cfg: Config, store: Store) -> None:
        self.cfg = cfg
        self.store = store

    def _unique_path(self, kind: str) -> Path:
        self.cfg.export_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = {"csv": ".csv", "json": ".json", "xlsx": ".xlsx"}[kind]
        candidate = self.cfg.export_dir / f"startups-{stamp}{suffix}"
        counter = 1
        while candidate.exists():
            candidate = self.cfg.export_dir / f"startups-{stamp}-{counter}{suffix}"
            counter += 1
        return candidate

    def _unique_sheet_path(self, kind: str, platform: str) -> Path:
        self.cfg.export_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = {"csv": ".csv", "xlsx": ".xlsx"}[kind]
        label = "-".join(part for part in (platform.lower(), "sheet") if part) or "sheet"
        candidate = self.cfg.export_dir / f"{label}-{stamp}{suffix}"
        counter = 1
        while candidate.exists():
            candidate = self.cfg.export_dir / f"{label}-{stamp}-{counter}{suffix}"
            counter += 1
        return candidate

    def _rows(self, *, confirmed_only: bool = False) -> list[dict[str, Any]]:
        limit = self.cfg.max_export_rows or max(1, self.store.counts()["total"])
        companies = self.store.list_companies(limit=limit, offset=0, only_confirmed=confirmed_only)
        return [company.to_export_row() for company in companies]

    def sheet_rows(self, *, platform: str = "") -> list[dict[str, Any]]:
        """The compact sheet: startup name, website, platform and members.

        Only companies whose published size is fully inside the target range are
        included, so 11-50 style headcounts never reach the sheet.
        """
        limit = self.cfg.max_export_rows or max(1, self.store.counts()["total"])
        wanted = platform.strip().lower()
        rows: list[dict[str, Any]] = []
        for company in self.store.list_companies(limit=limit, offset=0, only_confirmed=True):
            if wanted and company.platform.lower() != wanted:
                continue
            rows.append(
                {
                    "name": company.name,
                    "website": company.website,
                    "platform": company.platform,
                    "members": company.employee_count or "Unknown",
                }
            )
        return rows

    def export_sheet(self, kind: str, *, platform: str = "") -> ExportResult:
        """Write the compact startup sheet (CSV or XLSX)."""
        kind = kind.lower()
        if kind not in {"csv", "xlsx"}:
            raise ValueError(f"unsupported sheet format: {kind}")
        rows = self.sheet_rows(platform=platform)
        path = self._unique_sheet_path(kind, platform)
        if kind == "csv":
            self._write_sheet_csv(path, rows)
        else:
            path.write_bytes(xlsx_bytes(rows, columns=SHEET_COLUMNS, header_map=SHEET_HEADERS))
        self.store.add_export(f"sheet-{kind}", str(path), len(rows))
        return ExportResult(kind=kind, path=path, row_count=len(rows))

    def export(self, kind: str, *, confirmed_only: bool = False) -> ExportResult:
        kind = kind.lower()
        if kind not in {"csv", "json", "xlsx"}:
            raise ValueError(f"unsupported export format: {kind}")
        rows = self._rows(confirmed_only=confirmed_only)
        path = self._unique_path(kind)
        if kind == "csv":
            self._write_csv(path, rows)
        elif kind == "json":
            self._write_json(path, rows)
        else:
            path.write_bytes(xlsx_bytes(rows, columns=EXPORT_COLUMNS))
        self.store.add_export(kind, str(path), len(rows))
        return ExportResult(kind=kind, path=path, row_count=len(rows))

    def export_all(self, *, confirmed_only: bool = False) -> list[ExportResult]:
        return [
            self.export(kind, confirmed_only=confirmed_only) for kind in ("csv", "xlsx", "json")
        ]

    def _write_csv(self, path: Path, rows: Iterable[dict[str, Any]]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=list(EXPORT_COLUMNS),
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {column: cell_text(row.get(column, "")) for column in EXPORT_COLUMNS}
                )

    def _write_sheet_csv(self, path: Path, rows: Iterable[dict[str, Any]]) -> None:
        """Write the compact sheet with readable headers."""
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[SHEET_HEADERS.get(column, column) for column in SHEET_COLUMNS],
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        SHEET_HEADERS.get(column, column): cell_text(row.get(column, ""))
                        for column in SHEET_COLUMNS
                    }
                )

    def _write_json(self, path: Path, rows: list[dict[str, Any]]) -> None:
        companies = []
        for row in rows:
            item = dict(row)
            # JSON export should expose job URLs as a real array.
            try:
                parsed = json.loads(item.get("job_urls") or "[]")
                item["job_urls"] = parsed if isinstance(parsed, list) else []
            except TypeError, ValueError:
                item["job_urls"] = []
            item["size_match"] = item.get("size_match") == "yes"
            companies.append(item)
        payload = {
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "target_size": self.cfg.target_size_label,
            "count": len(companies),
            "companies": companies,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # Reports (the Telegram "Download reports" menu)
    # ------------------------------------------------------------------
    def _unique_report_path(self, scope: str, kind: str) -> Path:
        self.cfg.export_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = {"csv": ".csv", "json": ".json", "xlsx": ".xlsx", "txt": ".txt"}[kind]
        label = {
            "latest": "latest-run",
            "verified": "verified",
            "incomplete": "incomplete",
            "runs": "run-history",
            "summary": "run-summary",
            "all": "all-data",
        }.get(scope, scope)
        candidate = self.cfg.export_dir / f"{label}-{stamp}{suffix}"
        counter = 1
        while candidate.exists():
            candidate = self.cfg.export_dir / f"{label}-{stamp}-{counter}{suffix}"
            counter += 1
        return candidate

    @staticmethod
    def _run_row(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "job_id": str(row.get("job_id") or ""),
            "started_at": str(row.get("started_at") or ""),
            "finished_at": str(row.get("finished_at") or ""),
            "status": str(row.get("status") or ""),
            "mode": str(row.get("mode") or ""),
            "inspected": int(row.get("inspected") or 0),
            "eligible": int(row.get("eligible") or 0),
            "rejected": int(row.get("rejected") or 0),
            "duplicates_skipped": int(row.get("duplicates_skipped") or 0),
            "websites_verified": int(row.get("websites_verified") or 0),
            "incomplete": int(row.get("incomplete") or 0),
            "errors": int(row.get("errors") or 0),
            "retries": int(row.get("retries") or 0),
            "new_verified": int(row.get("new_verified") or 0),
            "note": str(row.get("note") or "")[:500],
        }

    def report_rows(self, scope: str, run_id: str = "") -> list[dict[str, Any]]:
        """Rows for one report scope (the shared schema across formats)."""
        scope = (scope or "").strip().lower()
        if scope == "latest":
            job = self.store.latest_scan_job() if not run_id else self.store.get_scan_job(run_id)
            job_id = str((job or {}).get("job_id") or "")
            if not job_id:
                return []
            return [
                company.to_report_row()
                for company in self.store.companies_for_run(job_id, "verified")
            ]
        if scope == "verified":
            return [company.to_report_row() for company in self.store.verified_companies()]
        if scope == "incomplete":
            return [company.to_report_row() for company in self.store.incomplete_report_companies()]
        if scope == "all":
            # One useful file with everything collected so far: verified
            # leads plus the leads that still need a website check.
            companies = {
                company.record_id: company
                for company in (
                    self.store.verified_companies() + self.store.incomplete_report_companies()
                )
            }
            return [
                company.to_report_row()
                for company in sorted(companies.values(), key=lambda item: item.name.casefold())
            ]
        if scope == "runs":
            return [self._run_row(row) for row in self.store.list_scan_jobs(limit=200)]
        raise ValueError(f"unknown report scope: {scope}")

    def export_report(self, scope: str, kind: str = "xlsx", run_id: str = "") -> ExportResult:
        """Write one report.  An empty result raises instead of writing a file."""
        kind = (kind or "").strip().lower()
        if kind not in {"csv", "json", "xlsx", "txt"}:
            raise ValueError(f"unsupported report format: {kind}")
        scope = (scope or "").strip().lower()
        if scope not in REPORT_SCOPES:
            raise ValueError(f"unknown report scope: {scope}")

        if kind == "txt" and scope == "latest":
            job = self.store.latest_scan_job() if not run_id else self.store.get_scan_job(run_id)
            job_id = str((job or {}).get("job_id") or "")
            if not job_id:
                raise EmptyReportError("There is no run to summarise yet.")
            return self.export_run_summary(job_id)

        rows = self.report_rows(scope, run_id)
        if not rows:
            raise EmptyReportError(
                f"There is nothing to export for '{REPORT_SCOPE_LABELS.get(scope, scope)}'."
            )
        path = self._unique_report_path(scope, kind)
        if scope == "runs":
            columns, headers, widths = RUN_COLUMNS, RUN_HEADERS, RUN_WIDTHS
            sheet = "Runs"
        else:
            columns, headers, widths = REPORT_COLUMNS, REPORT_HEADERS, REPORT_WIDTHS
            sheet = {
                "latest": "Latest run",
                "verified": "Verified",
                "incomplete": "Incomplete",
                "all": "All data",
            }.get(scope, "Report")
        if kind == "csv":
            self._write_report_csv(path, rows, columns, headers)
        elif kind == "json":
            self._write_report_json(path, rows, scope, columns, headers)
        elif kind == "xlsx":
            path.write_bytes(
                xlsx_bytes(
                    rows,
                    columns=columns,
                    header_map=headers,
                    sheet_name=sheet,
                    widths=widths,
                    link_columns=REPORT_LINK_COLUMNS if scope != "runs" else (),
                )
            )
        else:
            path.write_text(self._plain_table(rows, columns, headers), encoding="utf-8")
        self.store.add_export(f"report-{scope}-{kind}", str(path), len(rows))
        return ExportResult(kind=kind, path=path, row_count=len(rows), scope=scope, run_id=run_id)

    def _write_report_csv(
        self,
        path: Path,
        rows: list[dict[str, Any]],
        columns: tuple[str, ...],
        headers: dict[str, str],
    ) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[headers.get(column, column) for column in columns],
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        headers.get(column, column): cell_text(row.get(column, ""))
                        for column in columns
                    }
                )

    def _write_report_json(
        self,
        path: Path,
        rows: list[dict[str, Any]],
        scope: str,
        columns: tuple[str, ...],
        headers: dict[str, str],
    ) -> None:
        records = []
        for row in rows:
            record = {}
            for column in columns:
                value = row.get(column, "")
                record[headers.get(column, column)] = value
            records.append(record)
        payload = {
            "report": scope,
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "target_size": self.cfg.target_size_label,
            "count": len(records),
            "records": records,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _plain_table(
        rows: list[dict[str, Any]],
        columns: tuple[str, ...],
        headers: dict[str, str],
    ) -> str:
        lines: list[str] = []
        for row in rows:
            parts = []
            for column in columns:
                value = cell_text(row.get(column, ""))
                if column in {"website", "wellfound_url"} and value:
                    value = value.split("://", 1)[-1].split("/", 1)[0]
                parts.append(f"{headers.get(column, column)}: {value}")
            lines.append(" | ".join(parts))
        return "\n".join(lines) + ("\n" if lines else "")

    # ------------------------------------------------------------------
    # Run summary
    # ------------------------------------------------------------------
    def run_summary_text(self, job_id: str) -> str:
        """A compact, human readable summary of one run."""
        job = self.store.get_scan_job(job_id)
        if job is None:
            raise EmptyReportError(f"Run {job_id} was not found.")
        counts = self.store.scan_item_counts(job_id)
        items = self.store.scan_items(job_id)
        verified = [item for item in items if item.get("status") == "done"]
        lines = [
            f"Run {job.get('job_id')}",
            f"Mode: {job.get('mode')}",
            f"Status: {job.get('status')}",
            f"Started: {job.get('started_at')}",
            f"Finished: {job.get('finished_at') or '(still running)'}",
            f"Target size: {self.cfg.target_size_label} employees",
            "",
            "Counts",
            f"  Profiles discovered : {int(job.get('discovered') or 0)}",
            f"  Profiles inspected  : {int(job.get('inspected') or 0)}",
            f"  Eligible (1-{self.cfg.target_size_max})   : {int(job.get('eligible') or 0)}",
            f"  Rejected by size    : {int(job.get('rejected') or 0)}",
            f"  Duplicates skipped  : {int(job.get('duplicates_skipped') or 0)}",
            f"  Websites verified   : {int(job.get('websites_verified') or 0)}",
            f"  Incomplete          : {int(job.get('incomplete') or 0)}",
            f"  Errors              : {int(job.get('errors') or 0)}",
            f"  Retries             : {int(job.get('retries') or 0)}",
            f"  New verified leads  : {int(job.get('new_verified') or 0)}",
            (
                f"  Records written     : {int(job.get('inserted') or 0)} new / "
                f"{int(job.get('updated') or 0)} updated"
            ),
            (
                f"  Queue               : {counts.get('done', 0)} done, "
                f"{counts.get('rejected', 0)} rejected, {counts.get('failed', 0)} failed, "
                f"{counts.get('pending', 0)} pending"
            ),
        ]
        if job.get("note"):
            lines.extend(["", f"Note: {job['note']}"])
        if job.get("error"):
            lines.extend(["", f"Error: {job['error']}"])
        if verified:
            lines.extend(["", "Verified leads in this run"])
            for item in verified[:100]:
                name = item.get("name") or "(unnamed)"
                website = item.get("website") or "(no website)"
                lines.append(f"  - {name} · {website} · {item.get('employee_count') or '?'}")
            if len(verified) > 100:
                lines.append(f"  ... and {len(verified) - 100} more")
        return "\n".join(lines) + "\n"

    def export_run_summary(self, job_id: str) -> ExportResult:
        """Write the plain-text summary of one run."""
        text = self.run_summary_text(job_id)
        path = self._unique_report_path("summary", "txt")
        path.write_text(text, encoding="utf-8")
        self.store.add_export("report-summary-txt", str(path), 1)
        return ExportResult(kind="txt", path=path, row_count=1, scope="summary", run_id=job_id)
