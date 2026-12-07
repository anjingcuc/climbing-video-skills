"""Shared loader for the contract tests (stdlib unittest + jsonschema, base interpreter).

    python -m unittest discover -s tests -p "test_contract_*.py"
"""
import json
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent
FIXTURES = TESTS / "fixtures"
SCHEMAS = SKILL / "contracts"
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(TESTS))


def load_fixture(name):
    """A parsed contract fixture from tests/fixtures."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_lines(name):
    """Lines of a JSON Lines fixture, parsed."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def load_schema(name):
    """A parsed contract schema from the skill's contracts/."""
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
