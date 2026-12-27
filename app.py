"""LedgerFill - fills missing account codes in an Excel ledger. Run with: streamlit run app.py"""
from __future__ import annotations

import os
from html import escape
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from ledgerfill.excel import Ledger, LedgerError, read_ledger, write_ledger
from ledgerfill.model import MIN_ROWS, NotEnoughData, cross_test, trade_off
from ledgerfill.store import Store, reports

ROOT = Path(__file__).parent
SAMPLE = ROOT / "data" / "sample_ledger.xlsx"
LABELS = {"file": "In the file", "model": "Filled by the model", "person": "Chosen by a person", None: "Needs review"}
GREEN, BLUE, AMBER, INK, MUTED = "#d5f0df", "#d6e6fa", "#fce8b2", "#1c2b24", "#5c6b63"

st.set_page_config(page_title="LedgerFill", page_icon="▦", layout="wide")
st.html("""
<style>
.block-container {padding: 1.4rem 2rem 2rem; max-width: 1500px;}
[data-testid="stHeader"] {height: 0; background: transparent;}
.top {display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem 1.2rem; border-bottom: 3px solid #17694a; padding-bottom: .5rem;}
.top b {font-size: 1.7rem; color: #17694a;} .top span {color: #5c6b63;}
.fx {display: flex; border: 1px solid #c9d3cd; background: #fff; font-size: .95rem;}
.fx div {padding: .5rem .8rem;} .fx .ref {width: 5rem; text-align: center; border-right: 1px solid #c9d3cd; font-weight: 600;}
.fx .f {color: #17694a; font-style: italic; font-family: Georgia, serif; border-right: 1px solid #c9d3cd;}
.key {display: flex; flex-wrap: wrap; gap: .3rem 1.3rem; font-size: .88rem; color: #3b4a42;}
.key i {display: inline-block; width: .9rem; height: .9rem; margin-right: .4rem; vertical-align: -2px; border: 1px solid #c9d3cd;}
</style>""")

S = st.session_state


# --- State ------------------------------------------------------------------

@st.cache_data
def account_names() -> dict[str, str]:
    table = pd.read_csv(ROOT / "data" / "accounts.csv", dtype=str)
    return dict(zip(table["code"], table["name"]))


NAMES = account_names()


def label(code: str | None) -> str:
    return "" if not code else f"{code} {NAMES[code]}" if code in NAMES else code


def open_ledger(name: str, content: bytes) -> None:
    try:
        ledger = read_ledger(content)
    except LedgerError as error:
        S.message = ("error", str(error))
        return
    if "store" not in S:
        # In memory by default: each visitor has a private database that disappears with the session.
        S.store = Store(os.environ.get("LEDGERFILL_DB", ":memory:"))
    S.ledger, S.name = ledger, name
    S.file_id = S.store.add_file(name, ledger.digest, ledger.rows)
    S.sample = content == SAMPLE.read_bytes()
    S.version, S.message = S.get("version", 0) + 1, None


def fill(note: str = "") -> None:
    before = S.store.counts(S.file_id)
    try:
        after = S.store.fill(S.file_id, S.limit / 100)
    except NotEnoughData as error:
        S.message = ("error", str(error))
        return
    S.version += 1
    if note:
        more = after["model"] - before["model"]
        change = f"The model then filled {more} more." if more > 0 else "The model is still unsure about the others."
        S.message = ("success", f"{note} {change}")
    else:
        S.message = ("success", f"Filled {after['model']} blanks. Left {after['blank']} for you to review.")


def on_upload() -> None:
    if S.upload is not None:
        open_ledger(S.upload.name, S.upload.getvalue())


def on_correct(entry_id: int) -> None:
    if S.choice:
        S.store.correct(entry_id, S.choice)
        fill("Correction saved.")


if "ledger" not in S:
    S.message = None
    open_ledger("sample_ledger.xlsx", SAMPLE.read_bytes())

ledger: Ledger = S.ledger
entries = S.store.entries(S.file_id)
counts = S.store.counts(S.file_id)
missing_amount = int((entries["account"].isna() & entries["amount"].isna()).sum())
CHOICES = sorted({*NAMES, *entries["account"].dropna()})


# --- Header and toolbar -----------------------------------------------------

st.html(f'<div class="top"><b>LedgerFill</b><span>{escape(S.name)}</span><span>{len(entries):,} invoices</span></div>')

left, middle, right = st.columns([2.2, 2, 2], gap="large", vertical_alignment="bottom")
with left, st.popover("Open another file", width="stretch"):
    st.file_uploader("Excel ledger (.xlsx)", type="xlsx", key="upload", on_change=on_upload,
                     help="Columns needed: Supplier, Description, Amount, Account. French headers work too.")
    st.button("Open the sample", on_click=lambda: open_ledger("sample_ledger.xlsx", SAMPLE.read_bytes()))
    st.caption("Leave the account empty on the rows you want filled. Files stay in this session.")
with middle:
    st.slider("Fill only when at least this sure (%)", 30, 95, 80, 5, key="limit")
with right:
    st.button("Fill the blanks", type="primary", width="stretch", on_click=fill,
              disabled=not (counts["blank"] or counts["model"]))

if S.message:
    getattr(st, S.message[0])(S.message[1])
if missing_amount:
    st.warning(f"{missing_amount} blank rows have no readable amount, so they are left for review.")

tab_ledger, tab_review, tab_test, tab_sql = st.tabs(
    ["Ledger", f"Needs review ({counts['blank']})", "Can you trust it?", "SQL reports"])


# --- Ledger -----------------------------------------------------------------

def formula_bar(reference: str, text: str) -> None:
    st.html(f'<div class="fx"><div class="ref">{escape(reference)}</div><div class="f">fx</div><div>{escape(text)}</div></div>')


def explain(row: pd.Series) -> str:
    if row["source"] == "file":
        return f"{label(row['account'])}: already in the file"
    if row["source"] == "person":
        return f"{label(row['account'])}: chosen by a person, so the model learns from it"
    if row["source"] == "model":
        return f"{label(row['account'])}: {row['confidence']:.0%} sure, mainly because of {row['reason']}"
    if row["suggestion"] is None:
        return "Blank. Press Fill the blanks"
    if not row["confidence"]:
        return "Left blank: new supplier and no known words, so any answer would be a guess"
    return f"Left blank: best guess is {label(row['suggestion'])}, but only {row['confidence']:.0%} sure"


with tab_ledger:
    bar = st.container()
    options = ["All rows", "Filled by the model", "Needs review", "Chosen by a person"]
    view = st.segmented_control("Show", options, default="All rows", label_visibility="collapsed") or "All rows"
    shown = entries if view == "All rows" else entries[entries["source"].map(lambda s: LABELS[s]) == view]
    sheet = pd.DataFrame({
        "Row": shown["row_number"], "Date": pd.to_datetime(shown["entry_date"], errors="coerce"),
        "Supplier": shown["supplier"], "Description": shown["description"], "Amount": shown["amount"],
        "Account": shown["account"].map(label), "Confidence": shown["confidence"].where(shown["source"] != "person") * 100,
        "Chosen by": shown["source"].map(lambda s: LABELS[s]),
    })
    colours = {LABELS["model"]: GREEN, LABELS["person"]: BLUE, LABELS[None]: AMBER}
    styled = sheet.style.apply(
        lambda r: [f"background-color: {colours[r['Chosen by']]}" if c == "Account" and r["Chosen by"] in colours else ""
                   for c in r.index], axis=1)
    picked = st.dataframe(
        styled, hide_index=True, width="stretch", height=470, on_select="rerun", selection_mode="single-row",
        key=f"sheet_{S.version}_{view}",
        column_config={
            "Row": st.column_config.NumberColumn(width=55),
            "Date": st.column_config.DateColumn(format="DD/MM/YYYY", width=95),
            "Supplier": st.column_config.TextColumn(width=170), "Description": st.column_config.TextColumn(width=200),
            "Amount": st.column_config.NumberColumn(format="%.2f", width=95),
            "Account": st.column_config.TextColumn(width=210),
            "Confidence": st.column_config.NumberColumn(format="%.0f%%", width=95),
            "Chosen by": st.column_config.TextColumn(width=150)}).selection.rows
    with bar:
        if picked and picked[0] < len(shown):
            row = shown.iloc[picked[0]]
            column = chr(64 + ledger.columns["account"]) if ledger.columns["account"] <= 26 else "Row "
            text, fix = st.columns([3, 1.3], vertical_alignment="center")
            with text:
                formula_bar(f"{column}{row['row_number']}", explain(row))
            with fix:
                st.selectbox("Change the account", CHOICES, index=None, key="choice", format_func=label,
                             placeholder="Change this account", label_visibility="collapsed",
                             on_change=on_correct, args=(int(row.name),))
        else:
            formula_bar("", "Tick a row to see why its account was chosen, or to change it")
    st.html(f'<div class="key"><span><i style="background:{GREEN}"></i>Filled by the model: {counts["model"]}</span>'
            f'<span><i style="background:{AMBER}"></i>Needs review: {counts["blank"]}</span>'
            f'<span><i style="background:{BLUE}"></i>Chosen by a person: {counts["person"]}</span>'
            f'<span><i style="background:#fff"></i>In the file: {counts["file"]}</span></div>')
    if S.get("export", (None,))[0] != S.version:
        S.export = (S.version, write_ledger(ledger, entries, NAMES))
    st.download_button("Download the Excel file", S.export[1], f"{Path(S.name).stem}_filled.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --- Review -----------------------------------------------------------------

with tab_review:
    todo = entries[entries["account"].isna()].sort_values(["supplier", "row_number"])
    if todo.empty:
        st.success("Nothing left to review.")
    elif todo["suggestion"].isna().all() and not missing_amount:
        st.info("Press **Fill the blanks** first. The rows it isn't sure about will appear here.")
    else:
        st.write("Choose an account for **one row per supplier**, then save. The model learns and tries the others again. "
                 "Repeat with a row that is still here: that teaches it more than correcting several similar rows at once.")
        answers = st.data_editor(
            pd.DataFrame({
                "Row": todo["row_number"], "Supplier": todo["supplier"], "Description": todo["description"],
                "Amount": pd.to_numeric(todo["amount"]),
                "Best guess": [label(s) if c else "No idea" for s, c in zip(todo["suggestion"], todo["confidence"].fillna(0))],
                "Confidence": todo["confidence"] * 100, "Account": pd.Series([None] * len(todo), index=todo.index, dtype=object)}),
            hide_index=True, width="stretch", height=min(38 + 35 * len(todo), 500), key=f"review_{S.version}",
            disabled=["Row", "Supplier", "Description", "Amount", "Best guess", "Confidence"],
            column_config={
                "Row": st.column_config.NumberColumn(width=55),
                "Amount": st.column_config.NumberColumn(format="%.2f", width=95),
                "Confidence": st.column_config.NumberColumn(format="%.0f%%", width=95),
                "Account": st.column_config.SelectboxColumn("Account (choose)", options=[label(c) for c in CHOICES], width=230)})
        chosen = answers["Account"].dropna()
        if st.button("Save and learn", type="primary", disabled=chosen.empty):
            codes = {label(c): c for c in CHOICES}
            for entry_id, choice in chosen.items():
                S.store.correct(int(entry_id), codes[choice])
            fill(f"{len(chosen)} correction{'s' if len(chosen) > 1 else ''} saved.")
            st.rerun()


# --- Test -------------------------------------------------------------------

with tab_test:
    st.write("This hides a fifth of the coded rows, asks the model to fill them, and compares. It repeats until every row "
             "has been tested. The simple rule gives each supplier its usual account.")
    training = S.store.training_rows()
    signature = (len(training), int((training["source"] == "person").sum()), int(training.index.max()) if len(training) else 0)
    if st.button("Run the test", disabled=len(training) < MIN_ROWS):
        try:
            with st.spinner("Testing..."):
                S.test = (signature, cross_test(training))
        except NotEnoughData as error:
            st.error(str(error))
    if S.get("test", (None,))[0] == signature:
        tested = S.test[1]
        sure = tested[tested["confidence"] >= S.limit / 100]
        model, rule = (tested["account"] == tested["truth"]).mean(), (tested["rule"] == tested["truth"]).mean()
        row = st.columns(4)
        row[0].metric("Model, on every row", f"{model:.1%}")
        row[1].metric("Simple rule", f"{rule:.1%}")
        row[2].metric(f"Rows it fills at {S.limit}%", f"{len(sure) / len(tested):.1%}")
        row[3].metric("Right when it fills", f"{(sure['account'] == sure['truth']).mean():.1%}" if len(sure) else "n/a")
        if model > rule:
            st.success(f"The model beats the simple rule by {100 * (model - rule):.1f} points on this file.")
        else:
            st.warning("The model does not beat the simple rule on this file. Use the rule instead.")
        chart, errors = st.columns([3, 2], gap="large")
        with chart:
            st.markdown("##### Asking for more confidence")
            curve = trade_off(tested).rename(columns={"Filled": "Rows filled", "Right": "Right when filled"})
            curve = curve.melt("Limit", var_name="Line", value_name="Share").dropna()
            lines = alt.Chart(curve).mark_line(strokeWidth=2, point=True).encode(
                x=alt.X("Limit:Q", title="Confidence needed", axis=alt.Axis(format=".0%", grid=False), scale=alt.Scale(domain=[0.3, 0.95])),
                y=alt.Y("Share:Q", title=None, axis=alt.Axis(format=".0%"), scale=alt.Scale(zero=False)),
                color=alt.Color("Line:N", title=None, legend=alt.Legend(orient="top"),
                                scale=alt.Scale(domain=["Rows filled", "Right when filled"], range=["#257de0", "#f47230"])),
                tooltip=["Line:N", alt.Tooltip("Limit:Q", format=".0%"), alt.Tooltip("Share:Q", format=".1%")])
            limit = alt.Chart(pd.DataFrame({"Limit": [S.limit / 100]})).mark_rule(color=MUTED, strokeDash=[4, 4]).encode(x="Limit:Q")
            st.altair_chart((lines + limit).properties(height=300), width="stretch")
            st.caption("The dashed line is your current setting.")
        with errors:
            st.markdown("##### Most common mistakes")
            wrong = tested[tested["account"] != tested["truth"]]
            table = wrong.groupby(["truth", "account"]).size().sort_values(ascending=False).head(8).reset_index(name="Times")
            st.dataframe(pd.DataFrame({"In the file": table["truth"].map(label), "Model said": table["account"].map(label),
                                       "Times": table["Times"]}), hide_index=True, width="stretch")
            st.caption("The file can be wrong too, so some of these may be coding mistakes the model caught.")
        if S.sample:
            truth = pd.read_csv(ROOT / "data" / "sample_answers.csv", dtype={"account": str}, index_col="row")["account"]
            done = entries[entries["source"] == "model"]
            if len(done):
                right_ones = int((done["account"] == done["row_number"].map(truth)).sum())
                st.info(f"Sample file only: the blanks have known answers. The model filled {len(done)} and got {right_ones} right.")


# --- SQL --------------------------------------------------------------------

with tab_sql:
    queries = reports()
    title = st.selectbox("Report", list(queries))
    result = S.store.read(queries[title], file_id=S.file_id)
    if "account" in result:
        result["account"] = result["account"].map(label)
    st.dataframe(result, hide_index=True, width="stretch")
    with st.expander("See the SQL"):
        st.code(queries[title], language="sql")

st.caption("Educational project with invented data. Check the codes before using them in real accounts.")
