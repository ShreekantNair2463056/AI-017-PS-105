"""Golden-output test: the sample scenario must reproduce data/sample_expected.txt exactly.
The expected file was checked by hand against the business rules before being saved.
When the real Week 2 expected outputs arrive, add them here the same way."""
from pathlib import Path

from engine.commands import CommandRunner

DATA = Path(__file__).resolve().parent.parent / "data"


def run_file(name: str) -> str:
    with open(DATA / name, encoding="utf-8") as fh:
        out = CommandRunner().run(fh)
    return "\n".join(out).rstrip("\r\n")



def test_sample_scenario_matches_expected_output():
    expected = (DATA / "sample_expected.txt").read_text(encoding="utf-8")
    assert run_file("sample_commands.txt") == expected


def test_headline_numbers():
    text = run_file("sample_commands.txt")
    assert "TOTAL BILL                                      3,700.00" in text
    assert "Unpaid, raised as claim                           650.00" in text
    assert "Net payout                                    3,335.00" in text
    assert "TOTAL NET PAYOUT                                2,335.00" in text