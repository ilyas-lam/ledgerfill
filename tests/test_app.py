"""Runs the whole interface without a browser."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def start():
    app = AppTest.from_file(APP, default_timeout=120).run()
    assert not app.exception
    return app


def press(app, name):
    next(b for b in app.button if b.label == name).click().run()
    assert not app.exception


def test_fill_then_test():
    app = start()
    press(app, "Fill the blanks")
    assert "Filled" in app.success[0].value
    press(app, "Run the test")
    assert any("beats the simple rule" in s.value for s in app.success)
    assert any("Sample file only" in i.value for i in app.info)


@pytest.mark.parametrize("report", range(4))
def test_reports(report):
    app = start()
    box = next(b for b in app.selectbox if b.label == "Report")
    box.set_value(box.options[report]).run()
    assert not app.exception


def test_views():
    app = start()
    press(app, "Fill the blanks")
    for view in ("Filled by the model", "Needs review", "Chosen by a person"):
        app.button_group[0].set_value(view).run()
        assert not app.exception
