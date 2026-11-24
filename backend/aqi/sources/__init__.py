"""Data sources. Adding a new source only means adding a new DataSource subclass."""
from .. import config
from .base import DataSource, SourceError
from .openaq_source import OpenAQSource
from .openmeteo_source import OpenMeteoSource

__all__ = ["DataSource", "SourceError", "OpenAQSource", "OpenMeteoSource", "build_default_sources"]


def build_default_sources() -> list[DataSource]:
    """OpenAQ (measured, priority 1) first; Open-Meteo (modelled, priority 2) fills gaps."""
    return [OpenAQSource(api_key=config.openaq_api_key()), OpenMeteoSource()]
