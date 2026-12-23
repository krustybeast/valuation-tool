"""Tests marked `live` call real services (SEC, Yahoo) and are skipped unless `pytest --live`."""

import pytest


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="also run tests that use the network")
    parser.addoption("--browser", action="store_true", help="also run the Playwright browser test")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls a real external service (run with --live)")
    config.addinivalue_line("markers", "browser: drives the app in a real browser (run with --browser)")


def pytest_collection_modifyitems(config, items):
    for marker, option, reason in (
        ("live", "--live", "network test: run with --live"),
        ("browser", "--browser", "browser test: run with --browser (needs requirements-dev.txt)"),
    ):
        if config.getoption(option):
            continue
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)
