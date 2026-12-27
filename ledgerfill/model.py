"""The machine learning part: a random forest that suggests an account code.

It looks at three things: the supplier, the words in the description and the amount.
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.model_selection import KFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

FEATURES = ["supplier", "text", "size"]
MIN_ROWS = 30             # fewer coded rows than this is not enough to learn from
CORRECTION_WEIGHT = 10    # a correction by a person counts as much as this many old rows
TREES = 200
_WORD = re.compile(r"[^\W\d_]{3,}")


class NotEnoughData(ValueError):
    """The message is shown to the user."""


def words(text: str) -> list[str]:
    return _WORD.findall(str(text).lower())


def features(entries: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "supplier": entries["supplier"].astype(str).str.strip().str.lower(),
        "text": entries["description"].map(lambda t: " ".join(words(t))),
        # Log scale: the step from 50 to 500 matters more than from 5,050 to 5,500.
        "size": entries["amount"].abs().map(math.log1p),
    }, index=entries.index)


class AccountModel:
    def __init__(self, trees: int = TREES):
        self.pipeline = Pipeline([
            ("columns", ColumnTransformer([
                ("supplier", OneHotEncoder(handle_unknown="ignore"), ["supplier"]),
                ("text", CountVectorizer(analyzer=words, binary=True), "text"),
                ("size", "passthrough", ["size"]),
            ])),
            ("forest", RandomForestClassifier(n_estimators=trees, max_features=0.3, random_state=0, n_jobs=1)),
        ])

    def fit(self, entries: pd.DataFrame) -> "AccountModel":
        """`entries` needs: supplier, description, amount, account. Optional: weight."""
        if len(entries) < MIN_ROWS:
            raise NotEnoughData(f"At least {MIN_ROWS} coded rows are needed to learn from. There are {len(entries)}.")
        if entries["account"].nunique() < 2:
            raise NotEnoughData("The coded rows all use the same account, so there is nothing to learn.")
        x = features(entries)
        weight = entries["weight"].to_numpy(float) if "weight" in entries else None
        self.pipeline.fit(x, entries["account"].astype(str), forest__sample_weight=weight)
        self.suppliers = set(x["supplier"])
        self.vocabulary = set(self.pipeline["columns"].named_transformers_["text"].vocabulary_)
        self.usual_size = float(x["size"].median())
        return self

    @property
    def accounts(self) -> np.ndarray:
        return self.pipeline.classes_

    def predict(self, entries: pd.DataFrame) -> pd.DataFrame:
        """Best account and confidence: the average vote across all the trees."""
        x = features(entries)
        votes = self.pipeline.predict_proba(x)
        best = votes.argmax(axis=1)
        result = pd.DataFrame({"account": self.accounts[best], "confidence": votes.max(axis=1)}, index=entries.index)
        # Nothing the model knows: neither the supplier nor a single word. Never trust that.
        unknown = ~x["supplier"].isin(self.suppliers) & ~x["text"].map(lambda t: any(w in self.vocabulary for w in t.split()))
        result.loc[unknown, "confidence"] = 0.0
        return result

    def explain(self, entries: pd.DataFrame, accounts: pd.Series) -> pd.Series:
        """Hide one clue at a time and see which ones the answer really depends on."""
        x = features(entries)
        variants, keys = [x], [(i, "") for i in x.index]
        for index, row in x.iterrows():
            changes = [("supplier", {"supplier": ""}), ("amount", {"size": self.usual_size})]
            tokens = row["text"].split()
            changes += [(f'"{w}"', {"text": " ".join(t for t in tokens if t != w)})
                        for w in dict.fromkeys(tokens) if w in self.vocabulary]
            for name, change in changes:
                variants.append(pd.DataFrame([{**row.to_dict(), **change}]))
                keys.append((index, name))
        votes = self.pipeline.predict_proba(pd.concat(variants, ignore_index=True))
        column = {code: i for i, code in enumerate(self.accounts)}
        score = {key: votes[n, column[accounts[key[0]]]] for n, key in enumerate(keys)}
        reasons = {}
        for index in x.index:
            drops = {name: score[(index, "")] - value for (i, name), value in score.items() if i == index and name}
            top = [name for name, drop in sorted(drops.items(), key=lambda d: -d[1]) if drop >= 0.05][:2]
            reasons[index] = " + ".join(top) if top else "several clues together"
        return pd.Series(reasons, dtype="object")


# --- Honest testing ---------------------------------------------------------

def supplier_rule(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
    """The simple alternative: use the account this supplier usually gets."""
    key = lambda frame: frame["supplier"].astype(str).str.strip().str.lower()  # noqa: E731
    usual = train.groupby(key(train))["account"].agg(lambda s: s.mode().iloc[0])
    return key(test).map(usual).fillna(train["account"].mode().iloc[0])


def cross_test(entries: pd.DataFrame, folds: int = 5, trees: int = TREES) -> pd.DataFrame:
    """Hide a fifth of the coded rows, predict them, and repeat until all were tested."""
    if len(entries) < MIN_ROWS:
        raise NotEnoughData(f"At least {MIN_ROWS} coded rows are needed for a test. There are {len(entries)}.")
    parts = []
    for train, test in KFold(folds, shuffle=True, random_state=0).split(entries):
        seen, hidden = entries.iloc[train], entries.iloc[test]
        found = AccountModel(trees).fit(seen).predict(hidden)
        found["truth"] = hidden["account"].astype(str)
        found["rule"] = supplier_rule(seen, hidden).astype(str)
        parts.append(found)
    return pd.concat(parts).sort_index()


def trade_off(tested: pd.DataFrame) -> pd.DataFrame:
    """For each confidence limit: how much gets filled, and how much of it is right."""
    rows = []
    for limit in np.arange(0.3, 1.0, 0.05):
        kept = tested[tested["confidence"] >= limit]
        rows.append({"Limit": round(float(limit), 2), "Filled": len(kept) / len(tested),
                     "Right": (kept["account"] == kept["truth"]).mean() if len(kept) else np.nan})
    return pd.DataFrame(rows)
