"""Shared connection settings; credentials come from environment or Secret Manager."""
from exchange_rates.settings import database_settings


def connection_kwargs():
    return database_settings()
