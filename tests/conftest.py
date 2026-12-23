"""Fixtures shared by the tests."""

import logging
import sqlite3

import pytest

from role_radar.storage import Store


@pytest.fixture
def db(tmp_path):
    with Store(tmp_path / "test.db") as db:
        yield db


@pytest.fixture
def connection(db, tmp_path):
    """Direct access to the tables behind `db`, for what Store does not expose."""
    connection = sqlite3.connect(tmp_path / "test.db")
    yield connection
    connection.close()


@pytest.fixture
def log(caplog):
    """Returns what has been logged so far, as the console would show it."""
    caplog.set_level(logging.INFO, "role_radar")
    return lambda: "\n".join(caplog.messages)
