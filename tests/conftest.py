import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "fixtures"))

from make_fixtures import CONTAINER, opf3, write_epub, xhtml  # noqa: E402

from manuscriptlab.analyzers.common import Corpus  # noqa: E402
from manuscriptlab.config import load_config  # noqa: E402
from manuscriptlab.ingest import ingest  # noqa: E402
from manuscriptlab.nlp import process  # noqa: E402

FIXTURES = ROOT / "fixtures"


def build_epub(path: Path, chapters: list[list[str]]) -> Path:
    """chapters: list of lists of paragraph texts (plain text, XML-escaped by caller if needed)."""
    items = [(f"c{i}", f"c{i}.xhtml", "application/xhtml+xml", "") for i in range(1, len(chapters) + 1)]
    members = [("META-INF/container.xml", CONTAINER), ("OEBPS/content.opf", opf3(items, [(i[0], True) for i in items]))]
    for i, paras in enumerate(chapters, 1):
        members.append((f"OEBPS/c{i}.xhtml", xhtml(f"c{i}", "".join(f"<p>{p}</p>" for p in paras), "chapter")))
    write_epub(path, members)
    return path


@pytest.fixture
def make_corpus(tmp_path):
    counter = {"n": 0}

    def _make(chapters, cfg=None):
        counter["n"] += 1
        cfg = cfg or load_config()
        doc = ingest(build_epub(tmp_path / f"t{counter['n']}.epub", chapters), cfg)
        paras = process(doc, cfg)
        return doc, Corpus.build(paras, [s.section_id for s in doc.included_sections()]), cfg
    return _make
