"""ChemDraw import: compounds read from a .cdxml drawing."""
from pathlib import Path

import pytest

pytest.importorskip("rdkit")

from msparser.structures import (parse_charges_label, parse_formula, read_cdxml, suggest_charges,
                                 to_components)  # noqa: E501

SAMPLE = Path(__file__).parent / "data" / "sample.cdxml"


@pytest.fixture(scope="module")
def rows():
    return {r["structure"]: r for r in read_cdxml(SAMPLE.read_bytes(), "sample")}


def test_neutral_molecule_confirmed_by_chemdraw_values(rows):
    r = rows[1]
    assert (r["name"], r["formula"], r["type"]) == ("caffeine", "C8H10N4O2", "molecule")
    assert r["formula_check"] == "same" and r["mass_check"] == "MW same; exact mass same"
    assert r["charges_from"] == "suggested: check" and (r["positive"], r["negative"]) == (1, 0)


def test_ion_from_label(rows):
    r = rows[2]
    assert (r["name"], r["formula"], r["type"], r["positive"], r["negative"]) == ("sodium", "Na", "ion", 1, 0)


def test_charged_drawing_converted_to_neutral_form_and_wrong_formula_flagged(rows):
    r = rows[3]
    assert (r["name"], r["formula"], r["type"]) == ("acetic acid", "C2H4O2", "molecule")
    assert "converted to the neutral form" in r["note"]
    assert (r["positive"], r["negative"], r["charges_from"]) == (0, -1, "label")
    assert r["formula_check"].startswith("DIFFERENT: ChemDraw C3H4O2")   # deliberately wrong in the file


def test_permanent_ion_stays_ion(rows):
    r = rows[4]
    assert (r["formula"], r["type"], r["positive"], r["smiles"]) == ("C4H12N", "ion", 1, "C[N+](C)(C)C")


def test_helpers():
    from msparser.structures import formulas_match, neutral_formula

    assert parse_formula("Ca+2") == ({"Ca": 1}, 2) and parse_formula("C6H5O7 3-") == ({"C": 6, "H": 5, "O": 7}, -3)
    assert parse_formula("C2H3O2-") == ({"C": 2, "H": 3, "O": 2}, -1)
    assert parse_formula("C8H10N4O2") == ({"C": 8, "H": 10, "N": 4, "O": 2}, 0)
    assert formulas_match("C2H3O2-", "C2H3O2-") and formulas_match("Ca2+", "Ca+2")
    assert formulas_match("C6H5O7 3-", "C6H5O7-3") and not formulas_match("C3H4O2", "C2H4O2")
    assert neutral_formula("Ca+2") == "Ca" and neutral_formula("C4H12N+") == "C4H12N"
    assert neutral_formula("C2H3O2-") == "C2H3O2"
    assert parse_charges_label("+2 -1") == (2, -1) and parse_charges_label("0") == (0, 0)
    assert parse_charges_label("−3") == (0, -3)
    from rdkit import Chem

    assert suggest_charges(Chem.MolFromSmiles("OC(=O)CC(O)(C(=O)O)CC(=O)O")) == (1, -3)   # citric acid
    assert suggest_charges(Chem.MolFromSmiles("NCC(=O)O")) == (1, -1)                      # glycine
    assert suggest_charges(Chem.MolFromSmiles("CCCC")) == (0, 0)


def test_to_components(rows):
    existing = [{"name": "caffeine", "formula": "C8H10N4O2", "charges": [1], "mode": "proton"}]
    out = to_components([rows[1], rows[2], rows[3]], existing)
    assert [c["name"] for c in out] == ["caffeine", "caffeine 2", "sodium", "acetic acid"]
    assert out[2] == {"name": "sodium", "formula": "Na", "charges": [1], "mode": "intrinsic"}
    assert out[3]["charges"] == [-1] and out[3]["mode"] == "proton"


def test_charge_label_variants():
    from msparser.structures import _read_texts

    ana = "Chemical Formula: C5H4N2O4\nMolecular Weight: 156.0970"
    for label, expected in [("charge +1 -2", (1, -2)), ("charges: +1 -2", (1, -2)), ("Charge -2", (0, -2)),
                            ("charges +1", (1, 0)), ("H+ = -3", (0, -3)), ("charge: 0", (0, 0)),
                            ("charges: +1, \u22122", (1, -2))]:
        info = _read_texts([ana, label])
        assert "name" not in info, (label, info)                    # never taken as the name
        assert parse_charges_label(info["charges_label"]) == expected, label
    info = _read_texts(["orotic acid", "charge +1 -2"])
    assert info["name"] == "orotic acid" and parse_charges_label(info["charges_label"]) == (1, -2)
    assert "charges_label" not in _read_texts(["charged species"])  # a caption, not a label
