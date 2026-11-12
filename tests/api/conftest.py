"""Additive: register the `slow` marker used by the optional integration test."""


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: optional end-to-end integration (deselect with -m 'not slow')")
