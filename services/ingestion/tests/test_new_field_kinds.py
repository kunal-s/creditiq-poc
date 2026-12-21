"""Field kinds added with the document-fields adoption: TAN and UDIN formats, and yes/no facts read
from the wording that states them."""

import pytest

from ingestion.stages.extract import identifiers
from ingestion.stages.extract.normalise import normalise


@pytest.mark.parametrize("kind, value, ok", [
    ("tan", "CMBS12345F", True),
    ("tan", "CMBS1234F", False),
    ("udin", "25214536BMKXYZ1234", True),
    ("udin", "2521453BMKXYZ1234", False),
])
def test_tan_and_udin_formats(kind, value, ok):
    assert identifiers.check(kind, value)[0] is ok


def test_a_stated_fact_is_true_and_an_absent_one_stays_missing():
    assert normalise("Material Uncertainty Related to Going Concern", "present") == (True, None)
    assert normalise("   ", "present") == (None, "empty")


def test_a_financial_year_written_as_its_closing_date_reads_as_the_year_span():
    from ingestion.stages.extract.normalise import normalise

    # An income tax return's "Previous Year" line, as some layouts print it
    assert normalise("Year ended 31 March 2026", "financial_year") == ("2025-26", None)
    assert normalise("year ending 31.03.2025", "financial_year") == ("2024-25", None)
    # Spans and FY forms stay as the form checks expect them
    assert normalise("F.Y. 2024-2025", "financial_year") == ("2024-25", None)
    assert normalise("2025-26", "financial_year") == ("2025-26", None)
    assert normalise("FY2024", "financial_year") == ("FY2024", None)
    # Words with no year are not a year
    assert normalise("Previous year", "financial_year") == (None, "unparseable_financial_year")


def test_a_number_of_years_is_read_from_the_words_a_valuer_writes_around_it():
    # A valuation report's age and residual life, as a model reads them off the line
    assert normalise("46 years, taking a total life of 60 years for an RCC", "years") == (46, None)
    assert normalise("14 years (built in 2012)", "years") == (14, None)
    assert normalise("Residual life 32.5 yrs", "years") == (32.5, None)
    assert normalise("40", "years") == (40, None)
    # No number of years: missing, never a guess
    assert normalise("Not stated", "years") == (None, "unparseable_years")
    assert normalise("Built in 1980", "years") == (None, "unparseable_years")
