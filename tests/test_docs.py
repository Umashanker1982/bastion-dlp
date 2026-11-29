"""The documentation stays truthful: links work and the README's example is real."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = sorted([ROOT / "README.md", ROOT / "eval" / "README.md", *(ROOT / "docs").glob("*.md")])
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    return {_slug(m.group(1)) for m in re.finditer(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)}


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_point_to_real_files_and_headings(doc: Path):
    broken = []
    for target in LINK_RE.findall(doc.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        file_part, _, anchor = target.partition("#")
        dest = (doc.parent / file_part).resolve() if file_part else doc
        if "docs/results" in dest.as_posix() and not (ROOT / "docs" / "results").exists():
            continue  # generated on the developer's laptop by the research scripts
        if not dest.exists():
            broken.append(target)
        elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
            broken.append(target)
    assert not broken, f"broken links in {doc.name}: {broken}"


def test_readme_shows_the_brief_sample_output_bastion_really_gives():
    from bastion import redact
    from bastion.cli import SAMPLE

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert SAMPLE in readme
    assert redact(SAMPLE) in readme


def test_readme_python_example_is_real():
    from bastion import redact

    assert redact("Emily Carter from Infosys called.") == "[NAME] from [CLIENT_NAME] called."
