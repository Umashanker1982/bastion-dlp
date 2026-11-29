"""The scorer itself, and the start-up cache."""
import pickle

from bastion import gazetteer as gz
from bastion.engine import Engine
from bastion.evaluation import Example, evaluate, parse_markup
from bastion.types import Label, Span


def test_parse_markup():
    text, spans = parse_markup("[[Rahul|NAME]] met [[Acme Corp|CLIENT_NAME]].")
    assert text == "Rahul met Acme Corp."
    assert spans == [(0, 5, Label.NAME), (10, 19, Label.CLIENT_NAME)]


class FixedDetector:
    name = "fixed"

    def __init__(self, spans):
        self.spans = spans

    def detect(self, text):
        return self.spans


def test_scores_strict_lenient_and_leaks():
    text = "Mr. Patel met Rahul."
    ex = Example(text, ((4, 9, Label.NAME), (14, 19, Label.NAME)), "x", 1)
    # finds "Mr. Patel" (too long: lenient hit, strict miss) and misses "Rahul" (a leak)
    engine = Engine([FixedDetector([Span(0, 9, Label.NAME, "pattern.x", 0.9, "x")])],
                    gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 1))
    rep = evaluate(engine, [ex])
    assert (rep.strict["NAME"].tp, rep.strict["NAME"].fp, rep.strict["NAME"].fn) == (0, 1, 2)
    assert (rep.lenient["NAME"].tp, rep.lenient["NAME"].fn) == (1, 1)
    assert rep.leaked_chars == 5 and rep.sensitive_chars == 10


def test_trap_false_alarms_counted():
    engine = Engine([FixedDetector([Span(0, 4, Label.NAME, "pattern.x", 0.9, "x")])],
                    gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 1))
    rep = evaluate(engine, [Example("Mark the date.", (), "traps", 1)])
    assert (rep.trap_sentences, rep.trap_false_alarms) == (1, 1)


def test_cache_round_trip_and_rebuild(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "names_first.tsv").write_text("rahul\tclear\tF\n")
    monkeypatch.setattr(gz, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.delenv("BASTION_NO_CACHE", raising=False)

    g1, how1 = gz.load_cached(data)
    g2, how2 = gz.load_cached(data)
    assert (how1, how2) == ("text (cache written)", "cache")
    assert g2.first_names.get("Rahul") == ("clear", "F")

    (data / "names_first.tsv").write_text("rahul\tclear\tF\npriya\tclear\tF\n")  # lists changed
    g3, how3 = gz.load_cached(data)
    assert how3 == "text (cache written)" and g3.first_names.get("Priya") is not None
    assert len(list((tmp_path / "cache").glob("lists-*.pickle"))) == 1  # old copy removed


def test_damaged_cache_falls_back_to_text(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "names_first.tsv").write_text("rahul\tclear\tF\n")
    monkeypatch.setattr(gz, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.delenv("BASTION_NO_CACHE", raising=False)
    gz.load_cached(data)
    for f in (tmp_path / "cache").glob("lists-*.pickle"):
        f.write_bytes(b"not a pickle")
    g, how = gz.load_cached(data)
    assert how == "text (cache written)" and g.first_names.get("Rahul") is not None
    assert pickle.loads(next((tmp_path / "cache").glob("*.pickle")).read_bytes()).first_names.get("rahul")
