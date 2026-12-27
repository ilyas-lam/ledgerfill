"""Reads a ledger from Excel and writes the answers back into the same workbook."""
from __future__ import annotations

import hashlib
import math
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException

MAX_ROWS = 10_000
# English and French headers both work.
HEADERS = {
    "date": {"date"},
    "supplier": {"supplier", "vendor", "fournisseur", "tiers"},
    "description": {"description", "label", "libellé", "libelle"},
    "amount": {"amount", "montant", "montant ht"},
    "account": {"account", "account code", "compte", "code"},
}
REQUIRED = ("supplier", "description", "amount", "account")
COLOURS = {"model": "D5F0DF", "person": "D6E6FA", "blank": "FCE8B2"}


class LedgerError(ValueError):
    """The message is shown to the user."""


@dataclass
class Ledger:
    content: bytes
    sheet: str
    header_row: int
    columns: dict[str, int]
    rows: pd.DataFrame      # row_number, date, supplier, description, amount, account
    digest: str


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def clean_account(value) -> str | None:
    """626, 626.0 and ' 626 ' are the same account."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        value = int(value) if value.is_integer() else value
    return _text(value) or None


def clean_amount(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace("€", "")
        if "," in value:  # 1.234,56 (French) or 1,234.56 (English)
            value = value.replace(".", "").replace(",", ".") if value.rfind(",") > value.rfind(".") else value.replace(",", "")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_ledger(content: bytes) -> Ledger:
    try:
        book = load_workbook(BytesIO(content), data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
        raise LedgerError("This is not a readable .xlsx file.") from error
    for sheet in book.worksheets:
        for number, cells in enumerate(sheet.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
            names = [_text(c).lower() for c in cells]
            columns = {key: names.index(match) + 1 for key, options in HEADERS.items()
                       if (match := next((n for n in names if n in options), None))}
            if all(key in columns for key in REQUIRED):
                return _collect(content, sheet, number, columns)
    raise LedgerError("Could not find the columns Supplier, Description, Amount and Account in the first 10 rows.")


def _collect(content: bytes, sheet, header_row: int, columns: dict[str, int]) -> Ledger:
    if sheet.max_row - header_row > MAX_ROWS:
        raise LedgerError(f"This file is too long. The limit is {MAX_ROWS:,} rows.")
    rows = []
    for number, cells in enumerate(sheet.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        get = lambda key: cells[columns[key] - 1] if key in columns else None  # noqa: B023, E731
        supplier, description = _text(get("supplier")), _text(get("description"))
        if not supplier and not description:
            continue  # empty line or total
        day = get("date")
        rows.append({
            "row_number": number,
            "date": day.strftime("%Y-%m-%d") if isinstance(day, (date, datetime)) else _text(day) or None,
            "supplier": supplier, "description": description,
            "amount": clean_amount(get("amount")), "account": clean_account(get("account")),
        })
    if not rows:
        raise LedgerError("The sheet has headers but no invoices.")
    frame = pd.DataFrame(rows).astype({"account": object, "amount": object, "date": object})
    frame = frame.where(frame.notna(), None)
    return Ledger(content, sheet.title, header_row, columns, frame, hashlib.sha256(content).hexdigest())


def _safe(text: str) -> str:
    """Text starting with = + - or @ could run as a formula in Excel."""
    return "'" + text if text[:1] in "=+-@" else text


def write_ledger(ledger: Ledger, entries: pd.DataFrame, names: dict[str, str]) -> bytes:
    """Return the original workbook with the blanks filled, coloured and explained."""
    book = load_workbook(BytesIO(ledger.content))
    sheet = book[ledger.sheet]
    first_new = sheet.max_column + 1
    for offset, title in enumerate(("Chosen by", "Confidence", "Suggestion", "Reason")):
        cell = sheet.cell(ledger.header_row, first_new + offset, title)
        cell.font = Font(bold=True)
    for entry in entries.itertuples():
        if entry.source == "file":
            continue
        colour = PatternFill("solid", fgColor=COLOURS[entry.source or "blank"])
        cell = sheet.cell(entry.row_number, ledger.columns["account"])
        if entry.account:
            cell.value = int(entry.account) if entry.account.isdecimal() and not entry.account.startswith("0") else _safe(entry.account)
        cell.fill = colour
        sheet.cell(entry.row_number, first_new, {"model": "Model", "person": "Person"}.get(entry.source, "Needs review"))
        if pd.notna(entry.confidence):
            sheet.cell(entry.row_number, first_new + 1, float(entry.confidence)).number_format = "0%"
            sheet.cell(entry.row_number, first_new + 2, _safe(entry.suggestion))
            sheet.cell(entry.row_number, first_new + 3, _safe(entry.reason))
    for offset, width in enumerate((14, 12, 12, 34)):
        sheet.column_dimensions[sheet.cell(1, first_new + offset).column_letter].width = width

    title = next(t for t in ("LedgerFill", *(f"LedgerFill {n}" for n in range(2, 99))) if t not in book.sheetnames)
    summary = book.create_sheet(title)
    summary.append(["Account", "Name", "Invoices", "Total"])
    for cell in summary[1]:
        cell.font = Font(bold=True)
    account = sheet.cell(1, ledger.columns["account"]).column_letter
    amount = sheet.cell(1, ledger.columns["amount"]).column_letter
    tab = "'" + ledger.sheet.replace("'", "''") + "'"
    span = lambda c: f"{tab}!${c}${ledger.header_row + 1}:${c}${sheet.max_row}"  # noqa: E731
    codes = sorted({a for a in entries["account"] if a and a.isdecimal()})
    for line, code in enumerate(codes, start=2):  # live formulas, so the totals follow any later change
        summary.append([int(code), names.get(code, ""), f"=COUNTIF({span(account)},A{line})",
                        f"=SUMIF({span(account)},A{line},{span(amount)})"])
        summary.cell(line, 4).number_format = "#,##0.00"
    for column, width in zip("ABCD", (12, 28, 12, 16)):
        summary.column_dimensions[column].width = width
    out = BytesIO()
    book.save(out)
    return out.getvalue()
