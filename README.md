# LedgerFill

Every invoice a company receives needs an account code: 626 for telecoms, 6251 for travel, 6064 for office supplies. Someone usually types them in by hand.

LedgerFill learns from the rows that are already coded, fills the blanks in an Excel ledger, and **leaves the cell empty when it isn't sure**. In accounting, a blank is better than a wrong number.

## Demo

https://github.com/user-attachments/assets/43258529-d621-4fde-86e7-069e5baf5f05

In the video, 200 invoices have no account. One click fills 168 of them and leaves 32 for me to check. Kestrel Partners is a supplier the model has never seen, so it says "No idea" instead of guessing. I correct two of its invoices, and the model fills the other eight.

## Does it work?

I compared it with the obvious alternative: give each supplier its usual account. Each coded row was hidden, predicted, then checked.

| On 1,000 coded rows | Right |
|---|---|
| Simple rule: the supplier's usual account | 76.4% |
| LedgerFill, on every row | **95.2%** |
| LedgerFill, on the 91% of rows where it is at least 80% sure | **97.8%** |

Then I ran it on the 200 blank rows of the sample:

| | Filled | Right | Left for a person |
|---|---|---|---|
| First try | 168 | 168 | 32 |
| After 9 corrections, one per supplier | 180 | 179 | 11 |

**These results come from invented data.** I made it hard on purpose, with vague descriptions, new suppliers and 3% coding mistakes, but a real ledger will be messier. The app can run the same test on your own file.

## Why not a simple rule?

Because one supplier can need several accounts. In the sample, printer paper and a laptop come from the same shop:

| Supplier | Description | Amount | Account |
|---|---|---|---|
| Mercato Online | Printer paper | 45 | 6064 Office supplies |
| Mercato Online | Laptop | 1,500 | 2183 Office and IT equipment |

The model looks at the supplier, the words and the amount together.

## How it works

1. **Read:** openpyxl finds the columns, with English or French headers.
2. **Store:** the rows go into a SQLite database.
3. **Learn:** a random forest (200 decision trees) trains on the coded rows.
4. **Fill:** the trees vote. If their confidence is below your limit, the cell stays blank.
5. **Explain:** it hides one clue at a time to see which ones the answer depends on.
6. **Correct:** your corrections count 10 times more than an old row when it learns again.
7. **Export:** you get the same workbook back, with coloured cells and a summary sheet using live formulas.

## Design choices

- **It never learns from its own guesses.** Only rows coded by people are used for training. Otherwise one mistake could teach it to repeat itself.
- **No answer for complete strangers.** If it knows neither the supplier nor a single word, it doesn't guess.
- **Compared with a baseline.** If the model doesn't beat the simple rule on your file, the app tells you to use the rule.
- **Your data stays yours.** By default the database lives in memory and disappears with the session.

## The SQL

The [schema](sql/schema.sql) and four [reports](sql/reports) are plain SQL files, using CTEs and window functions:

- spend by account
- suppliers that need several accounts
- possible coding mistakes in the original file
- who chose each account: the file, the model or a person

## Run it

You need **Python 3.10 or later**. Check your version first:

```bash
python3 --version
```

Then:

```bash
git clone https://github.com/ilyas-lam/ledgerfill.git
cd ledgerfill
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The app opens at `http://localhost:8501` with the sample ledger. No API key is needed.

To use your own file, it needs the columns **Supplier, Description, Amount and Account**, at least 30 coded rows, and empty account cells where you want an answer.

To keep corrections between sessions, save the database to a file:

```bash
LEDGERFILL_DB=ledger.db python -m streamlit run app.py
```

Only do this on your own computer. On a shared website, every visitor would use the same database.

To run the tests:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

### Common problems

| Message | Fix |
|---|---|
| `No matching distribution found` | Your Python may be too old, which is common with the version Apple provides on macOS. Install a newer one from [python.org](https://www.python.org/downloads/), open a new terminal, delete the `.venv` folder and start again from `python3 -m venv .venv`. |
| `command not found: python` or `streamlit` | The virtual environment is not active. Run `source .venv/bin/activate` from the project folder. |
| `python3` is not recognised on Windows | Use `py` instead of `python3`. |

## Known limits

- The confidence is the average vote of the trees, not a guarantee. One of the 180 rows it filled was wrong.
- It can only suggest accounts that already appear in the coded rows.
- It copies habits. If the past coding is wrong, the model learns the mistake.
- It looks at one line at a time. It knows nothing about VAT, contracts or accounting periods.
- The account list is a simplified version of the French chart of accounts.

## Project structure

```
app.py          Streamlit interface
ledgerfill/     Excel reading and writing, model, database
sql/            Schema and reports
data/           Sample ledger, its answers and account names
scripts/        Creates the sample data
tests/          Tests
```

## About

This is an educational project. All suppliers and invoices are invented. Check the codes before using them in real accounts.

[MIT License](LICENSE)
