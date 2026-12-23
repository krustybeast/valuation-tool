"""The real app, with the live loader replaced by the recorded EDGAR fixtures
(tests/browser/fake_loader.py). Run by tests/test_browser.py through `streamlit run`,
so the browser test needs no network."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data import live_company  # noqa: E402
from tests.browser.fake_loader import fake_load_company  # noqa: E402

# Patched before app is first imported, so app's `from data.live_company import
# load_company` binds the fake. Streamlit reruns this file; the import is cached.
live_company.load_company = fake_load_company
import app  # noqa: E402

app.load_company = fake_load_company

if __name__ == "__main__":  # streamlit run executes this file as __main__
    app.main()
