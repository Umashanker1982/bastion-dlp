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


def test_parse_census2010(tmp_path):
    z = make_zip(tmp_path / "census.zip", {"Names_2010Census.csv":
        "name,rank,count,prop100k\nSMITH,1,2442977,828.19\nSHARMA,3000,25000,8.5\nALL OTHER NAMES,0,29312001,9936\n"})
    assert bd.parse_census2010(z) == {"Smith": 2442977, "Sharma": 25000}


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

    bd.write_tsv(tmp_path / "names_first.tsv", [("emily", "clear", "FS")], "First names")
    assert b"\r\n" not in (tmp_path / "names_first.tsv").read_bytes()  # LF on every OS
    g = gz.load(tmp_path)
    assert g.first_names.get("Emily") == ("clear", "FS")


# ------------------------------------------------------------------------- pipeline v2 sources

def make_census2020(path: Path, header: str, rows: list[tuple]) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Table 1. Frequently occurring names, 2020 Census"])
    ws.append([])
    ws.append([header, "RANK", "FREQUENCY (COUNT)", "PROPORTION"])
    for r in rows:
        ws.append(list(r))
    ws.append(["ALL OTHER NAMES", None, 9_999_999, 0.1])
    wb.save(path)
    return path


def test_parse_census2020_first_and_last(tmp_path):
    first = make_census2020(tmp_path / "f.xlsx", "FIRST NAME",
                            [("PRIYADARSHINI", 9000, 464, 0.0), ("RAHUL", 3000, 12000, 0.0)])
    last = make_census2020(tmp_path / "l.xlsx", "LAST NAME", [("SHARMA", 2000, 46467, 0.0)])
    assert bd.parse_census2020(first) == {"Priyadarshini": 464, "Rahul": 12000}
    assert bd.parse_census2020(last) == {"Sharma": 46467}


def test_parse_geonames_postal_marks_urban_districts(tmp_path):
    rows = ["IN\t500033\tJubilee Hills S.O\tTelangana\t36\tHyderabad\t536",
            "IN\t500084\tKondapur B.O\tTelangana\t36\tRangareddy\t536",
            "IN\t521001\tRamapuram B.O\tAndhra Pradesh\t28\tKrishna\t505"]
    z = make_zip(tmp_path / "IN_postal.zip", {"IN.txt": "\n".join(rows), "readme.txt": "x"})
    assert bd.parse_geonames_postal(z) == {"Jubilee Hills": True, "Kondapur": True, "Ramapuram": False}


@pytest.mark.parametrize("title,expected", [
    ("MICROSOFT CORP", "Microsoft"),
    ("Meta Platforms, Inc.", "Meta Platforms"),
    ("AMAZON COM INC", "Amazon"),
    ("Goldman Sachs Group Inc", "Goldman Sachs"),
    ("JPMORGAN CHASE & CO", "Jpmorgan Chase"),
    ("Infosys Ltd", "Infosys"),
    ("3M CO", None),                     # too short to look up safely
    ("BANK OF AMERICA CORP /DE/", "Bank of America"),   # state of incorporation stripped
    ("WELLS FARGO & COMPANY/MN", "Wells Fargo"),
    ("AIB Group plc/ADR", "Aib"),
    ("X", None),
])
def test_normalize_company(title, expected):
    assert bd.normalize_company(title) == expected


def test_parse_sec_and_onet(tmp_path):
    sec = tmp_path / "sec.json"
    sec.write_text(json.dumps({"0": {"cik_str": 1, "ticker": "MSFT", "title": "MICROSOFT CORP"},
                               "1": {"cik_str": 2, "ticker": "INFY", "title": "Infosys Ltd"}}))
    assert bd.parse_sec(sec) == ["Microsoft", "Infosys"]
    onet = tmp_path / "jobs.csv"
    onet.write_text("\ufeffO*NET-SOC Code,Title,Job Title,Short Title,Source(s)\n"
                    "11-2021.00,Marketing Managers,Marketing Director,,04\n"
                    "15-1252.00,Software Developers,Software Engineer (SWE),SWE,04\n", encoding="utf-8")
    assert bd.parse_onet(onet) == ["Marketing Director", "Marketing Managers", "SWE",
                                   "Software Developers", "Software Engineer"]


def test_compile_lists_with_duckdb(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "CLEAN", tmp_path / "clean")
    out = bd.compile_lists({
        "first": [("Emily", 900_000, "S"), ("Emily", 500_000, "F"), ("Grace", 50_000, "S"),
                  ("Will", 80_000, "S"), ("Priyadarshini", 464, "F")],
        "last": [("Sharma", 46_467, "L"), ("Sharma", 25_000, "C")],
        "place": [("Hyderabad", 6_800_000, "G", True), ("Of", 0, "G", True),
                  ("Ramapuram", 0, "P", False)],
        "company": [("Microsoft", "E"), ("Goldman Sachs", "E"), ("The", "E")],
    })
    assert out["first"] == [("emily", "clear", "FS"), ("grace", "ambiguous", "S"),
                            ("priyadarshini", "clear", "F")]
    assert out["last"] == [("sharma", "clear", "CL")]
    assert out["place"] == [("hyderabad", "clear", "G"), ("ramapuram", "ambiguous", "P")]
    assert [k for k, _, _ in out["company"]] == ["goldman sachs", "microsoft"]
    assert (tmp_path / "clean" / "name_lists.parquet").exists()


def test_parse_linguist(tmp_path):
    yml = tmp_path / "languages.yml"
    yml.write_text("---\n# comment\nPython:\n  type: programming\n  aliases:\n  - python3\n"
                   "Jupyter Notebook:\n  type: markup\n\"Cap'n Proto\":\n  type: programming\nC++:\n  type: programming\n")
    assert bd.parse_linguist(yml) == ["C++", "Cap'n Proto", "Jupyter Notebook", "Python"]


def test_parse_hunspell_keeps_only_lower_case_words(tmp_path):
    dic = tmp_path / "en.dic"
    dic.write_text("5\nmark/MDGS\ngrace/EDSMG\nRahul\nYork/M\nreading/M\n")
    assert bd.parse_hunspell(dic) == {"mark", "grace", "reading"}


def test_lowercase_safe_uses_the_dictionary(monkeypatch):
    monkeypatch.setattr(bd, "_zipf", lambda w: {"high point": 5.3, "mark": 5.0}.get(w, 3.0))
    lists = {
        "first": [("rahul", "clear", "FK"), ("mark", "clear", "S")],
        "last": [("sharma", "clear", "L")],
        "place": [("hyderabad", "clear", "GI"), ("high point", "clear", "G"), ("reading", "clear", "GP")],
        "company": [("infosys", "clear", "E"), ("oracle", "clear", "E")],
        "place_population": {"hyderabad": 6_800_000, "high point": 112_000, "reading": 230_000},
    }
    seeds = {"first": set(), "last": set(), "place": {"jubilee hills"}, "company": set()}
    out = bd.lowercase_safe(lists, seeds, {"mark", "reading", "oracle", "high", "point", "jubilee", "hills"})
    assert set(out) == {("first", "rahul"), ("last", "sharma"), ("place", "hyderabad"),
                        ("place", "jubilee hills"), ("company", "infosys")}
