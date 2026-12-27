"""Creates the sample ledger. Every supplier and invoice is invented.

The data is made hard on purpose: suppliers that need several accounts, vague
descriptions, coding mistakes, and suppliers that never appear in the coded rows.
"""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

DATA = Path(__file__).resolve().parent.parent / "data"
CODED, BLANK, MISTAKES = 1000, 200, 0.03

# supplier: [(account, descriptions, lowest amount, highest amount, weight)]
SUPPLIERS = {
    "Mercato Online": [
        ("6064", ["Printer paper", "Pens and notebooks", "Ink cartridges", "Desk supplies", "Order"], 12, 180, 6),
        ("6063", ["Keyboard and mouse", "Desk lamp", "Monitor", "Headset", "Order"], 35, 480, 4),
        ("2183", ["Laptop", "Monitor", "Workstation", "Order"], 520, 2400, 3),
    ],
    "Burolia": [
        ("6064", ["Office supplies", "Paper and folders", "Binders and labels", "Monthly order"], 20, 260, 8),
        ("2183", ["Office desks", "Meeting table", "Monthly order"], 540, 3200, 2),
    ],
    "Nordwell IT": [
        ("2183", ["Laptop", "Server", "Network equipment"], 650, 5200, 4),
        ("6063", ["Cables and adapters", "Docking station", "Network equipment"], 25, 470, 3),
        ("615", ["Laptop repair", "Server maintenance", "Support visit"], 90, 900, 4),
        ("651", ["Antivirus licence", "Backup licence"], 60, 800, 2),
    ],
    "Stackline Software": [("651", ["Monthly subscription", "Software licence", "User licences"], 30, 1200, 7)],
    "TeleNova": [
        ("626", ["Mobile plan", "Fibre internet", "Phone lines", "Monthly bill"], 30, 420, 8),
        ("6063", ["Phone handset", "Router"], 60, 450, 1),
    ],
    "PostaRapid": [
        ("626", ["Stamps", "Registered letters", "Mail"], 8, 140, 4),
        ("624", ["Parcel delivery", "Pallet shipping", "Express delivery"], 25, 600, 4),
    ],
    "Transluxo Freight": [("624", ["Pallet shipping", "Freight to warehouse", "Delivery"], 90, 1800, 5)],
    "RailEuropa": [("6251", ["Train ticket", "Return ticket", "Rail pass"], 25, 320, 7)],
    "AeroLynx": [("6251", ["Flight", "Return flight", "Extra baggage"], 60, 900, 4)],
    "Hotel Belvedere": [
        ("6251", ["Hotel room", "Two nights", "Room and breakfast"], 85, 520, 4),
        ("6257", ["Client dinner", "Seminar room and lunch", "Client event"], 120, 1900, 3),
    ],
    "Brasserie Lutin": [("6257", ["Client lunch", "Client dinner", "Team lunch"], 35, 380, 5)],
    "CityDrive": [
        ("6251", ["Taxi", "Airport transfer"], 12, 95, 4),
        ("613", ["Car lease", "Van lease"], 280, 750, 3),
    ],
    "Immovia": [
        ("613", ["Office rent", "Parking rent", "Quarterly rent"], 700, 6200, 5),
        ("615", ["Lift repair", "Common area maintenance"], 90, 900, 2),
    ],
    "Voltaris Energy": [("6061", ["Electricity", "Gas", "Monthly bill"], 90, 1400, 6)],
    "AquaServ": [("6061", ["Water bill", "Quarterly bill"], 40, 380, 3)],
    "Securia Assurances": [("616", ["Office insurance", "Vehicle insurance", "Liability insurance", "Annual premium"], 120, 2800, 4)],
    "Cabinet Morvan": [("6226", ["Accounting fees", "Audit fees", "Quarterly fees"], 350, 4800, 4)],
    "Delacroix Avocats": [("6226", ["Legal advice", "Contract review", "Fees"], 250, 3900, 3)],
    "Pixel & Plume": [
        ("623", ["Ad campaign", "Brochure design", "Flyers"], 150, 3400, 5),
        ("6226", ["Consulting", "Brand strategy advice"], 400, 3200, 2),
    ],
    "MediaPulse": [("623", ["Online ads", "Social media ads", "Ad campaign"], 80, 2600, 5)],
    "Banque Rivage": [("627", ["Account fees", "Card fees", "Transfer fees", "Monthly fees"], 4, 160, 6)],
    "CleanPro": [("615", ["Office cleaning", "Window cleaning", "Monthly service"], 110, 720, 5)],
}
# These appear only in the blank rows, so the model has never seen them.
NEW_SUPPLIERS = {
    "Kestrel Partners": [("6226", ["Services January", "Services February", "Services March", "Services April"], 900, 2600, 10)],
    "Vetiver Studio": [("623", ["Flyers", "Brochure design"], 180, 900, 4)],
    "Oslo Meridian": [("6251", ["Ref 4471", "Ref 5120", "Ref 8803"], 70, 400, 4)],
}


def invoice(rng: random.Random, suppliers: dict, supplier: str | None = None) -> tuple:
    if supplier is None:
        names = list(suppliers)
        supplier = rng.choices(names, [sum(u[4] for u in suppliers[n]) for n in names])[0]
    uses = suppliers[supplier]
    account, descriptions, low, high, _ = rng.choices(uses, [u[4] for u in uses])[0]
    amount = round(low * (high / low) ** rng.random(), 2)
    day = date(2026, 1, 2) + timedelta(days=rng.randrange(330))
    return day, supplier, rng.choice(descriptions), amount, account


def build(seed: int = 7) -> tuple[list[tuple], list[tuple]]:
    rng = random.Random(seed)
    codes = sorted({use[0] for uses in SUPPLIERS.values() for use in uses})
    coded = []
    for _ in range(CODED):
        *row, account = invoice(rng, SUPPLIERS)
        if rng.random() < MISTAKES:
            account = rng.choice([c for c in codes if c != account])
        coded.append((*row, account))
    new = [invoice(rng, NEW_SUPPLIERS, name) for name, uses in NEW_SUPPLIERS.items() for _ in range(uses[0][4])]
    blank = new + [invoice(rng, SUPPLIERS) for _ in range(BLANK - len(new))]
    return coded, blank


def main() -> None:
    coded, blank = build()
    rows = sorted([(r, True) for r in coded] + [(r, False) for r in blank], key=lambda item: item[0][:4])
    book = Workbook()
    sheet = book.active
    sheet.title = "Ledger"
    sheet.append(["Date", "Supplier", "Description", "Amount", "Account"])
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="E7EFEA")
    answers = []
    for number, ((day, supplier, text, amount, account), known) in enumerate(rows, start=2):
        sheet.append([day, supplier, text, amount, int(account) if known else None])
        sheet.cell(number, 1).number_format = "dd/mm/yyyy"
        sheet.cell(number, 4).number_format = "#,##0.00"
        if not known:
            answers.append((number, account))
    for column, width in zip("ABCDE", (12, 24, 30, 12, 10)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    book.save(DATA / "sample_ledger.xlsx")
    with open(DATA / "sample_answers.csv", "w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([("row", "account"), *answers])


if __name__ == "__main__":
    main()
