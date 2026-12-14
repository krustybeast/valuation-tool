"""Tests marked `live` call real services (SEC, Yahoo) and are skipped unless `pytest --live`."""

import pytest


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="also run tests that use the network")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls a real external service (run with --live)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="network test: run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
