"""The dataset build script: parsers and classification, on tiny fixture files."""
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_data", ROOT / "scripts" / "build_data.py")
bd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bd)


def make_zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def test_parse_ssa_sums_years(tmp_path):
    z = make_zip(tmp_path / "ssa.zip", {
        "yob2000.txt": "Emily,F,25000\nRahul,M,300\n",
        "yob2001.txt": "Emily,F,24000\n",
        "NationalReadMe.pdf": "ignored",
    })
    assert bd.parse_ssa(z) == {"Emily": 49000, "Rahul": 300}


def test_parse_census(tmp_path):
    z = make_zip(tmp_path / "census.zip", {"Names_2010Census.csv":
        "name,rank,count,prop100k\nSMITH,1,2442977,828.19\nSHARMA,3000,25000,8.5\nALL OTHER NAMES,0,29312001,9936\n"})
    assert bd.parse_census(z) == {"Smith": 2442977, "Sharma": 25000}


def geonames_row(name, ascii_name, alternates, code, pop):
    cols = ["1", name, ascii_name, alternates, "0", "0", "P", code, "IN"] + [""] * 5 + [str(pop)] + ["", "", "", ""]
    return "\t".join(cols)


def test_parse_geonames_filters_features_and_alternates(tmp_path):
    rows = [geonames_row("Hyderābād", "Hyderabad", "Hyderabad City,HYD", "PPLA", 6_809_970),
            geonames_row("Jubilee Hills", "Jubilee Hills", "", "PPLX", 0),
            geonames_row("Small Village", "Small Village", "", "PPL", 900),
            geonames_row("Big Town", "Big Town", "", "PPL", 120_000)]
    z = make_zip(tmp_path / "IN.zip", {"IN.txt": "\n".join(rows), "readme.txt": "x"})
    out = bd.parse_geonames(z, bd.INDIA_FEATURES, bd.INDIA_MIN_POP_PPL, bd.BIG_CITY)
    assert set(out) == {"Hyderabad", "Hyderabad City", "Jubilee Hills", "Big Town"}


@pytest.mark.parametrize("name,people,expected", [
    ("Priyadarshini", 0, "clear"),        # rare word
    ("Rahul", 9000, "clear"),             # rare enough as a word
    ("Emily", 900_000, "clear"),          # common word, but far more common as a name
    ("Grace", 50_000, "ambiguous"),       # an everyday word too
    ("Will", 80_000, None),               # extremely common word: dropped
    ("the", 0, None),                     # not a name shape
])
def test_classify_name(name, people, expected):
    assert bd.classify_name(name, people) == expected


@pytest.mark.parametrize("name,pop,expected", [
    ("Hyderabad", 6_800_000, "clear"),
    ("Mobile", 190_000, "ambiguous"),
    ("New York", 8_000_000, "clear"),
    ("Of", 20_000, None),
])
def test_classify_place(name, pop, expected):
    assert bd.classify_place(name, pop) == expected


def test_written_tsv_loads_back(tmp_path):
    from bastion import gazetteer as gz

    table = {}
    bd.merge(table, "Emily", "clear", "S")
    bd.merge(table, "Emily", "ambiguous", "W")
    bd.write_tsv(tmp_path / "names_first.tsv", table, "First names")
    (tmp_path / "names_last.tsv").write_text("")
    (tmp_path / "places.tsv").write_text("")
    for f in ("seed_first_names.txt", "seed_last_names.txt", "seed_places.txt"):
        (tmp_path / f).write_text("# empty\n")
    g = gz.load(tmp_path)
    assert g.first_names.get("emily") == ("clear", "SW")
