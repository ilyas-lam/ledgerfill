from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

from ledgerfill.excel import LedgerError, clean_account, clean_amount, read_ledger, write_ledger
from ledgerfill.model import AccountModel, NotEnoughData, cross_test, supplier_rule, trade_off
from ledgerfill.store import Store, reports

DATA = Path(__file__).parent.parent / "data"
SAMPLE = (DATA / "sample_ledger.xlsx").read_bytes()
ANSWERS = pd.read_csv(DATA / "sample_answers.csv", dtype={"account": str}, index_col="row")["account"]


def workbook(rows, header=("Date", "Supplier", "Description", "Amount", "Account"), before=0):
    book = Workbook()
    for _ in range(before):
        book.active.append(["My company"])
    book.active.append(list(header))
    for row in rows:
        book.active.append(list(row))
    out = BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture
def sample():
    ledger, store = read_ledger(SAMPLE), Store()
    return ledger, store, store.add_file("sample.xlsx", ledger.digest, ledger.rows)


def right(store, file_id):
    done = store.entries(file_id).query("source == 'model'")
    return (done["account"] == done["row_number"].map(ANSWERS)).mean()


# --- Excel --------------------------------------------------------------------

@pytest.mark.parametrize("raw, clean", [
    (89.9, 89.9), ("1 234,56 €", 1234.56), ("1.234,56", 1234.56), ("1,234.56", 1234.56), ("-12,5", -12.5),
    ("abc", None), (None, None), (float("nan"), None), (True, None)])
def test_amounts(raw, clean):
    assert clean_amount(raw) == clean


@pytest.mark.parametrize("raw, clean", [(626, "626"), (626.0, "626"), (" 626 ", "626"), ("", None), (None, None), ("0601", "0601")])
def test_accounts(raw, clean):
    assert clean_account(raw) == clean


def test_french_headers_below_a_title():
    ledger = read_ledger(workbook([("02/01/2026", "Burolia", "Papier", "12,50", None)],
                                  ("Date", "Fournisseur", "Libellé", "Montant", "Compte"), before=3))
    assert ledger.header_row == 4 and ledger.rows.iloc[0]["row_number"] == 5
    assert ledger.rows.iloc[0]["amount"] == 12.5 and ledger.rows.iloc[0]["account"] is None


@pytest.mark.parametrize("content", [b"not excel", workbook([], ("A", "B")), workbook([])])
def test_bad_files_are_explained(content):
    with pytest.raises(LedgerError):
        read_ledger(content)


def test_the_original_workbook_is_kept(sample):
    ledger, store, file_id = sample
    store.fill(file_id, 0.8)
    entries = store.entries(file_id)
    before, book = load_workbook(BytesIO(SAMPLE))["Ledger"], load_workbook(BytesIO(write_ledger(ledger, entries, {})))
    after = book["Ledger"]
    for entry in entries.itertuples():
        for column in range(1, 5):
            assert after.cell(entry.row_number, column).value == before.cell(entry.row_number, column).value
        cell = after.cell(entry.row_number, 5)
        assert cell.value == (int(entry.account) if entry.account else None)
        assert (cell.fill.fgColor.rgb == "00D5F0DF") == (entry.source == "model")
    assert book["LedgerFill"]["C2"].value.startswith("=COUNTIF(")


def test_text_can_never_become_a_formula():
    rows = [("", "Shop", "Paper", 10, "6064")] * 20 + [("", "Rail", "Train", 50, "6251")] * 20 + [("", "Shop", "Paper", 11, None)]
    ledger, store = read_ledger(workbook(rows)), Store()
    file_id = store.add_file("x", ledger.digest, ledger.rows)
    store.correct(store.entries(file_id).index[-1], "=1+1")
    sheet = load_workbook(BytesIO(write_ledger(ledger, store.entries(file_id), {}))).worksheets[0]
    assert sheet.cell(42, 5).value == "'=1+1"


# --- Model ----------------------------------------------------------------------

def test_it_beats_the_simple_rule_on_hidden_rows(sample):
    _, store, _ = sample
    tested = cross_test(store.training_rows(), trees=60)
    model, rule = (tested["account"] == tested["truth"]).mean(), (tested["rule"] == tested["truth"]).mean()
    assert len(tested) == 1000 and model > 0.93 and model > rule + 0.15
    curve = trade_off(tested)
    assert curve["Filled"].is_monotonic_decreasing and curve["Right"].iloc[-1] > curve["Right"].iloc[0]


def test_the_same_supplier_can_get_different_accounts(sample):
    model = AccountModel().fit(sample[1].training_rows())
    found = model.predict(pd.DataFrame({"supplier": ["Mercato Online"] * 2, "description": ["Printer paper", "Laptop"], "amount": [45, 1500]}))
    assert list(found["account"]) == ["6064", "2183"]


def test_no_guess_when_nothing_is_known(sample):
    model = AccountModel().fit(sample[1].training_rows())
    assert model.predict(pd.DataFrame({"supplier": ["Zyx"], "description": ["Qwerty 12"], "amount": [100]}))["confidence"].iloc[0] == 0


def test_too_little_data_is_refused():
    few = pd.DataFrame({"supplier": ["A"] * 5, "description": ["x"] * 5, "amount": [1.0] * 5, "account": ["626"] * 5})
    with pytest.raises(NotEnoughData, match="30"):
        AccountModel().fit(few)
    with pytest.raises(NotEnoughData, match="same account"):
        AccountModel().fit(pd.concat([few] * 10, ignore_index=True))


def test_supplier_rule():
    seen = pd.DataFrame({"supplier": ["A", "A", "a ", "B"], "account": ["1", "1", "2", "3"]})
    assert list(supplier_rule(seen, pd.DataFrame({"supplier": ["A", "B", "New"]}))) == ["1", "3", "1"]


# --- Database -------------------------------------------------------------------

def test_fill_only_touches_blanks(sample):
    _, store, file_id = sample
    before = store.entries(file_id).query("source == 'file'")["account"]
    counts = store.fill(file_id, 0.8)
    assert store.entries(file_id).loc[before.index, "account"].equals(before)
    assert counts["model"] + counts["blank"] == 200 and counts["model"] > 150
    assert right(store, file_id) > 0.97


def test_a_higher_limit_fills_fewer_rows(sample):
    _, store, file_id = sample
    assert store.fill(file_id, 0.95)["model"] < store.fill(file_id, 0.5)["model"]


def test_it_learns_a_new_supplier_from_a_few_corrections(sample):
    """Correct one row, let it learn, then correct one that is still blank."""
    _, store, file_id = sample
    store.fill(file_id, 0.8)
    new = store.entries(file_id).query("supplier == 'Kestrel Partners'").index
    assert len(new) == 10 and store.entries(file_id).loc[new, "account"].isna().all()
    corrections = 0
    while len(blank := store.entries(file_id).loc[new].query("account.isna()")):
        store.correct(blank.index[0], "6226")
        store.fill(file_id, 0.8)
        corrections += 1
    after = store.entries(file_id).loc[new]
    assert corrections <= 3 and (after["account"] == "6226").all()
    assert (after["source"] == "person").sum() == corrections  # corrections are never overwritten


def test_it_never_learns_from_its_own_guesses(sample):
    _, store, file_id = sample
    before = len(store.training_rows())
    store.fill(file_id, 0.3)
    assert len(store.training_rows()) == before


def test_the_same_file_is_counted_once(sample):
    ledger, store, file_id = sample
    assert store.add_file("again.xlsx", ledger.digest, ledger.rows) == file_id
    assert len(store.training_rows()) == 1000


def test_corrections_survive_a_restart(tmp_path):
    path, ledger = str(tmp_path / "ledger.db"), read_ledger(SAMPLE)
    store = Store(path)
    file_id = store.add_file("x", ledger.digest, ledger.rows)
    entry = store.entries(file_id).query("account.isna()").index[0]
    store.correct(entry, "6226")
    store.db.close()
    assert Store(path).entries(file_id).loc[entry, "source"] == "person"


def test_reports_run_and_add_up(sample):
    _, store, file_id = sample
    results = {title: store.read(sql, file_id=file_id) for title, sql in reports().items()}
    assert len(results) == 4 and all(len(r) for r in results.values())
    assert results["Who chose the account"]["invoices"].sum() == 1200
    assert results["Spend by account"]["share_pct"].sum() == pytest.approx(100, abs=1)
