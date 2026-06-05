"""Bespoke parsers for the top ~30 high-trust sources.

Everything else falls through to crawler.parsers.generic_parser.GenericParser.
The ``parser_class`` column on a Source names one of these classes.
"""
from crawler.parsers.custom.ema_parser import EMAParser
from crawler.parsers.custom.fda_parser import FDAParser
from crawler.parsers.custom.novo_nordisk_parser import NovoNordiskParser

# Registry: Source.parser_class string -> parser class.
CUSTOM_PARSERS = {
    "FDAParser": FDAParser,
    "EMAParser": EMAParser,
    "NovoNordiskParser": NovoNordiskParser,
}

__all__ = ["FDAParser", "EMAParser", "NovoNordiskParser", "CUSTOM_PARSERS"]
