"""Compounds from ChemDraw drawings (.cdxml files).

Each separate structure on the drawing becomes one proposed compound with its
formula, computed from the structure. Text placed next to a structure is read:

- ChemDraw "Analysis" text (Chemical Formula, Exact Mass, Molecular Weight) is
  compared with the formula and masses computed from the structure;
- "name: <name>" (or a plain one-line caption) gives the compound name;
- "charges: +2 -1" (also "charge +2 -1", "H+ = -1") gives how many H+ a
  molecule can gain (+) and lose (-); a sign not written means 0, and
  "charges: 0" means none. Without it, the ranges are suggested from the
  acidic and basic groups of the structure and must be checked.

A structure drawn in a charged form that can be neutralized by adding or
removing protons (carboxylate, ammonium, zwitterion) is converted to its
neutral form; a structure that stays charged (Na+, quaternary ammonium) is
proposed as an ion.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter

ANALYSIS_KEYS = {
    "formula": ("chemical formula", "molecular formula", "formula"),
    "exact_mass": ("exact mass", "monoisotopic mass"),
    "mw": ("molecular weight", "mol. wt.", "mol. wt", "mw", "molecular mass"),
}
CHARGE_LABEL = re.compile(r"(?i)\s*(?:charges?|h\+)\s*[:=]?\s*((?:[+\-\u2212]?\s*\d\s*[,;]?\s*)+)")
TOL_MW = 0.05       # g/mol, ChemDraw rounds to 2 decimals
TOL_EXACT = 0.005   # Da
ACID_SMARTS = [
    "[CX3](=O)[OX2H1]",           # carboxylic acid
    "[SX4](=O)(=O)[OX2H1]",       # sulfonic acid
    "[PX4](=O)[OX2H1]",           # phosphoric / phosphonic acid OH
]
BASE_SMARTS = [
    "[NX3;H2,H1,H0;!$(N-C=[O,S,N]);!$(N-S(=O)=O);!$(N-a);!$(N#*);!$(N=*)]",  # aliphatic amine
    "[nX2;r6]",                   # pyridine-type nitrogen
    "[nX2;r5;$(n:c:[nH])]",       # imidazole-type nitrogen
    "[NX3][CX3]=[NX2]",           # amidine / guanidine
]


# --------------------------------------------------------------- formulas
def parse_formula(text: str) -> tuple[Counter, int]:
    """Formula text -> (element counts, charge). Charge notations: 'C2H3O2-'
    (charge 1), 'Ca+2' (RDKit), 'C6H5O7 3-' (charge after a space). In
    'Ca2+' the digit is read as an atom count; formulas_match also tries it
    as the charge."""
    t = text.strip().replace("\u2212", "-").replace("\u207a", "+").replace("\u207b", "-")
    charge = 0
    if " " in t:
        body, _, ch = t.partition(" ")
        m = re.fullmatch(r"(\d*)([+-])(\d*)", ch.replace(" ", ""))
        if not m:
            raise ValueError(f"not a formula: {text}")
        charge = int(m.group(1) or m.group(3) or 1) * (1 if m.group(2) == "+" else -1)
    elif m := re.fullmatch(r"(.*?)([+-])(\d+)", t):
        body, charge = m.group(1), int(m.group(3)) * (1 if m.group(2) == "+" else -1)
    elif m := re.fullmatch(r"(.*?)([+-])", t):
        body, charge = m.group(1), 1 if m.group(2) == "+" else -1
    else:
        body = t
    body = body.replace(" ", "")
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d*)+", body):
        raise ValueError(f"not a formula: {text}")
    counts = Counter()
    for el, n in re.findall(r"([A-Z][a-z]?)(\d*)", body):
        counts[el] += int(n) if n else 1
    return counts, charge


def formulas_match(chemdraw: str, structure: str) -> bool:
    """True if a ChemDraw formula text and a structure formula are the same.
    A digit just before a final sign ('C2H3O2-', 'Ca2+') is read both as an
    atom count and as the charge."""
    target = parse_formula(structure)
    t = chemdraw.strip().replace(" ", "")
    readings = [parse_formula(chemdraw)]
    if m := re.fullmatch(r"(.*?[A-Za-z])(\d+)([+-])", t):
        readings.append(parse_formula(f"{m.group(1)} {m.group(2)}{m.group(3)}"))
    return target in readings


def neutral_formula(formula: str) -> str:
    """RDKit formula without its charge: 'C4H12N+' -> 'C4H12N', 'Ca+2' -> 'Ca',
    'C2H3O2-' -> 'C2H3O2' (RDKit writes the charge sign first)."""
    return re.sub(r"[+-]\d*$", "", formula.strip())


# --------------------------------------------------------------- drawing
def _text_of(t: ET.Element) -> str:
    return "".join(s.text or "" for s in t.iter("s")) or (t.text or "")


def _box(el: ET.Element):
    bb = el.get("BoundingBox")
    if bb:
        x1, y1, x2, y2 = (float(v) for v in bb.split()[:4])
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
    p = el.get("p")
    if p:
        x, y = (float(v) for v in p.split()[:2])
        return x, y, x, y
    return None


def _fragments(page: ET.Element) -> list[ET.Element]:
    """Top-level structures: fragments not nested in an atom (a ChemDraw
    abbreviation such as Ph holds its own fragment inside its atom)."""
    out = []

    def walk(el):
        for ch in el:
            if ch.tag == "fragment":
                out.append(ch)
            elif ch.tag != "n":
                walk(ch)
    walk(page)
    return out


def _fragment_box(frag: ET.Element):
    boxes = [_box(n) for n in frag.findall("n")]
    boxes = [b for b in boxes if b]
    if not boxes:
        return _box(frag)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _distance(a, b) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def _read_texts(texts: list[str]) -> dict:
    """ChemDraw Analysis values, name and charge labels from texts near a structure."""
    info: dict = {}
    for text in texts:
        for line in re.split(r"[\r\n]+", text):
            line = line.strip()
            if not line:
                continue
            # charge label, with or without ":" or "=": "charges: +1 -2", "charge +1 -2", "H+ = -3"
            m = CHARGE_LABEL.fullmatch(line)
            if m:
                info["charges_label"] = m.group(1)
                continue
            key, sep, value = line.partition(":")
            k, value = key.strip().lower(), value.strip()
            if sep and k in ("name", "compound"):
                info["name"] = value
            elif sep and any(k == a for a in ANALYSIS_KEYS["formula"]):
                info["formula_chemdraw"] = value.replace(" ", "")
            elif sep and any(k == a for a in ANALYSIS_KEYS["exact_mass"]):
                info["exact_mass_chemdraw"] = _number(value)
            elif sep and any(k == a for a in ANALYSIS_KEYS["mw"]):
                info["mw_chemdraw"] = _number(value)
            elif not sep and "name" not in info and len(line) <= 60:
                info["name"] = line  # plain caption under or next to the structure
    return info


def _number(text: str):
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", text)
    return float(m.group(0).replace(",", ".")) if m else None


def parse_charges_label(text: str) -> tuple[int, int]:
    """'+2 -1' -> (2, -1); '-3' -> (0, -3); '0' -> (0, 0)."""
    vals = [int(v) for v in re.findall(r"[+-]?\d", text.replace("\u2212", "-"))]
    pos = max([v for v in vals if v > 0], default=0)
    neg = min([v for v in vals if v < 0], default=0)
    if any(v > 3 or v < -3 for v in vals):
        raise ValueError(f"charges must be between -3 and +3: {text}")
    return pos, neg


# --------------------------------------------------------------- chemistry
def suggest_charges(mol) -> tuple[int, int]:
    """Suggested H+ range from acidic and basic groups (at most 3 each).
    Without such a group: +1 if the molecule has N or O (protonation)."""
    from rdkit import Chem

    acids = set()
    for sm in ACID_SMARTS:
        for match in mol.GetSubstructMatches(Chem.MolFromSmarts(sm)):
            acids.add(match[-1])
    bases = set()
    for sm in BASE_SMARTS:
        for match in mol.GetSubstructMatches(Chem.MolFromSmarts(sm)):
            bases.add(match[0])
    pos = min(3, len(bases))
    if pos == 0 and any(a.GetSymbol() in ("N", "O") for a in mol.GetAtoms()):
        pos = 1
    return pos, -min(3, len(acids))


def _single_cdxml(frag: ET.Element) -> str:
    return ('<?xml version="1.0" encoding="UTF-8" ?><CDXML><page id="1">'
            + ET.tostring(frag, encoding="unicode") + "</page></CDXML>")


def read_cdxml(data: bytes | str, source: str = "") -> list[dict]:
    """Proposed compounds of one ChemDraw XML file, one per structure."""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import Descriptors
    from rdkit.Chem import rdMolDescriptors as rd
    from rdkit.Chem.MolStandardize import rdMolStandardize

    RDLogger.DisableLog("rdApp.*")
    root = ET.fromstring(data if isinstance(data, (bytes, str)) else bytes(data))
    rows = []
    for page in root.iter("page"):
        frags = _fragments(page)
        boxes = [_fragment_box(f) for f in frags]
        # each text goes to the nearest structure (texts inside atoms are atom labels)
        near: dict[int, list[str]] = {i: [] for i in range(len(frags))}
        atom_texts = {id(t) for f in frags for n in f.iter("n") for t in n.iter("t")}
        for t in page.iter("t"):
            if id(t) in atom_texts:
                continue
            tb = _box(t)
            if tb is None or not frags:
                continue
            dists = [_distance(tb, b) if b else float("inf") for b in boxes]
            near[dists.index(min(dists))].append(_text_of(t))
        for i, frag in enumerate(frags):
            row = dict(source=source, structure=i + 1, smiles="", name="", formula="", type="",
                       positive=0, negative=0, charges_from="", charge_drawn=0, note="",
                       formula_check="", mass_check="")
            info = _read_texts(near[i])
            try:
                mols = Chem.MolsFromCDXML(_single_cdxml(frag))
            except Exception as e:  # unreadable structure: reported, not fatal
                row["note"] = f"structure not read: {e}"
                rows.append(row)
                continue
            if not mols or mols[0] is None:
                row["note"] = "structure not read (abbreviation or generic group?)"
                rows.append(row)
                continue
            mol = mols[0]
            drawn = Chem.GetFormalCharge(mol)
            row["charge_drawn"] = drawn
            row["formula_structure"] = rd.CalcMolFormula(mol)
            row["mw_structure"] = round(Descriptors.MolWt(mol), 2)
            row["exact_mass_structure"] = round(Descriptors.ExactMolWt(mol), 4)
            notes = []
            # compare with the ChemDraw Analysis text, as drawn
            fc = info.get("formula_chemdraw")
            if fc:
                try:
                    same = formulas_match(fc, row["formula_structure"])
                    row["formula_check"] = "same" if same else f"DIFFERENT: ChemDraw {fc}"
                except ValueError:
                    row["formula_check"] = f"ChemDraw formula not read: {fc}"
            else:
                row["formula_check"] = "no ChemDraw formula"
            checks = []
            if info.get("mw_chemdraw") is not None:
                checks.append("MW same" if abs(info["mw_chemdraw"] - row["mw_structure"]) <= TOL_MW
                              else f"MW DIFFERENT: ChemDraw {info['mw_chemdraw']}")
            if info.get("exact_mass_chemdraw") is not None:
                checks.append("exact mass same"
                              if abs(info["exact_mass_chemdraw"] - row["exact_mass_structure"]) <= TOL_EXACT
                              else f"exact mass DIFFERENT: ChemDraw {info['exact_mass_chemdraw']}")
            row["mass_check"] = "; ".join(checks) or "no ChemDraw mass"
            # neutral (proton) form when possible
            neutral = rdMolStandardize.Uncharger().uncharge(Chem.Mol(mol))
            nq = Chem.GetFormalCharge(neutral)
            if drawn != 0 and nq == 0:
                notes.append(f"drawn with charge {drawn:+d}; converted to the neutral form")
                mol, drawn_was = neutral, drawn
            else:
                drawn_was = 0
            charge = Chem.GetFormalCharge(mol)
            row["smiles"] = Chem.MolToSmiles(mol)
            row["formula"] = neutral_formula(rd.CalcMolFormula(mol))
            row["name"] = info.get("name") or f"{source or 'structure'} {i + 1}".strip()
            if charge != 0:
                row["type"] = "ion"
                row["positive"], row["negative"] = (charge, 0) if charge > 0 else (0, charge)
                row["charges_from"] = "structure"
                if abs(charge) > 3:
                    notes.append("charge beyond +/-3: not supported")
            else:
                row["type"] = "molecule"
                if "charges_label" in info:
                    try:
                        row["positive"], row["negative"] = parse_charges_label(info["charges_label"])
                        row["charges_from"] = "label"
                    except ValueError as e:
                        notes.append(str(e))
                if not row["charges_from"]:
                    row["positive"], row["negative"] = suggest_charges(mol)
                    row["charges_from"] = "suggested: check"
                if drawn_was:  # the drawn charge is a known protonation state
                    if drawn_was > 0:
                        row["positive"] = max(row["positive"], min(3, drawn_was))
                    else:
                        row["negative"] = min(row["negative"], max(-3, drawn_was))
            if "." in row["smiles"]:
                notes.append("several pieces in one structure: draw them apart to get one compound each")
            row["note"] = "; ".join(notes)
            rows.append(row)
    return rows


def to_components(rows: list[dict], existing: list[dict]) -> list[dict]:
    """Compound-list entries (as stored in components.yaml) for the imported rows,
    appended to `existing`. Names are kept unique by adding a number."""
    from .targets import Component
    from .ui_shared_charges import expand_charges

    out = list(existing)
    names = {c["name"] for c in out}
    for r in rows:
        mode = "intrinsic" if r["type"] == "ion" else "proton"
        charges = expand_charges(int(r["positive"]), int(r["negative"]), mode)
        if mode == "intrinsic" and not charges:
            raise ValueError(f"{r['name']}: an ion needs a charge")
        name, k = str(r["name"]).strip() or "compound", 2
        base = name
        while name in names:
            name, k = f"{base} {k}", k + 1
        Component(name, r["formula"], tuple(charges), mode).composition()  # validates the formula
        names.add(name)
        out.append({"name": name, "formula": r["formula"], "charges": charges, "mode": mode})
    return out
