import json
import zipfile
from pathlib import Path

import pytest

from manuscriptlab.config import load_config, sha256_file
from manuscriptlab.ingest import IngestError, canonical, ingest, inventory, parse_xml

FIX = Path(__file__).resolve().parents[1] / "fixtures"
CFG = load_config()


def flat(doc):
    return [[s.section_id, s.member_path, s.included, s.exclusion_reason,
             [[b.paragraph_id, b.kind, b.text] for b in s.blocks]] for s in doc.sections]


def test_synthetic_matches_frozen_golden_ordered_text():
    doc = ingest(FIX / "synthetic.epub", CFG)
    golden = json.loads((FIX / "expected/synthetic.ingest.json").read_text(encoding="utf-8"))
    assert flat(doc) == [[g["section_id"], g["member_path"], g["included"], g["reason"], g["blocks"]] for g in golden]


def test_spine_order_differs_from_zip_and_filename_order():
    names = [n for n in zipfile.ZipFile(FIX / "synthetic.epub").namelist() if n.endswith(("c.xhtml", "a.xhtml", "b.xhtml"))]
    assert names == ["OEBPS/b.xhtml", "OEBPS/a.xhtml", "OEBPS/c.xhtml"]
    doc = ingest(FIX / "synthetic.epub", CFG)
    assert [s.member_path for s in doc.included_sections()] == ["OEBPS/c.xhtml", "OEBPS/a.xhtml", "OEBPS/b.xhtml"]


def test_epub2_exact_canonical_text():
    doc = ingest(FIX / "epub2.epub", CFG)
    assert flat(doc) == [
        ["S0001", "OEBPS/Text/cover.xhtml", False, "non-narrative OPF guide type cover",
         [["S0001-P0001", "paragraph", "Two Rooms"]]],
        ["S0002", "OEBPS/Text/room1.xhtml", True, None,
         [["S0002-P0001", "heading", "Room One"],
          ["S0002-P0002", "paragraph", "The first room held a single chair and a window."],
          ["S0002-P0003", "paragraph", "It’s fine, she thought. It’s fine & quiet."]]],
        ["S0003", "OEBPS/Text/room2.xhtml", True, None,
         [["S0003-P0001", "heading", "Room Two"],
          ["S0003-P0002", "paragraph", "The second room was cold — colder than the first."],
          ["S0003-P0003", "paragraph", "“Shut it,” she said… and he did."]]],
    ]


def test_exclusions_reported_with_reasons():
    inv = inventory(ingest(FIX / "synthetic.epub", CFG))
    reasons = {e["section_id"]: e["reason"] for e in inv["sections_excluded"]}
    assert reasons == {
        "S0001": "non-narrative epub:type titlepage",
        "S0002": "navigation document",
        "S0003": "non-narrative OPF guide type dedication",
        "S0006": "no prose text (image-only, empty or heading-only)",
        "S0008": "non-linear spine item",
    }
    assert inv["sections_included"] == 3
    assert any("images only" in w for w in inv["warnings"])


def test_structure_markers_and_script_exclusion():
    doc = ingest(FIX / "synthetic.epub", CFG)
    blocks = doc.block_index()
    assert blocks["S0004-P0010"].kind == "scene_break"
    assert blocks["S0005-P0011"].kind == "scene_break"
    assert blocks["S0004-P0001"].kind == "heading"
    assert all("alert(" not in b.text for b in blocks.values())
    assert "\n" in blocks["S0005-P0012"].text  # <br/> preserved as line break


def test_ids_reproducible_and_input_unchanged():
    path = FIX / "synthetic.epub"
    before = sha256_file(path)
    a, b = ingest(path, CFG), ingest(path, CFG)
    assert flat(a) == flat(b)
    assert a.sha256 == before == sha256_file(path)


@pytest.mark.parametrize("name,message", [
    ("bad_unsafe_path.epub", "Unsafe archive entry"),
    ("bad_duplicate.epub", "duplicate"),
    ("bad_entity.epub", "ENTITY"),
    ("bad_external_entity.epub", "ENTITY"),
    ("bad_external_resource.epub", "External manifest resource"),
    ("bad_drm.epub", "DRM"),
    ("bad_malformed_xml.epub", "Malformed XML"),
    ("bad_no_container.epub", "container.xml"),
    ("bad_no_prose.epub", "not a successful empty review"),
    ("bad_not_zip.epub", "Not a readable"),
    ("bad_path_traversal_href.epub", "Unsafe path"),
])
def test_bad_archives_rejected(name, message):
    path = FIX / "bad" / name
    before = sha256_file(path)
    with pytest.raises(IngestError, match=message):
        ingest(path, CFG)
    assert sha256_file(path) == before


def test_configurable_size_limits(tmp_path):
    cfg = load_config()
    cfg["ingest"]["max_member_bytes"] = 1000
    with pytest.raises(IngestError, match="size limit"):
        ingest(FIX / "synthetic.epub", cfg)
    cfg = load_config()
    cfg["ingest"]["max_entries"] = 5
    with pytest.raises(IngestError, match="entries"):
        ingest(FIX / "synthetic.epub", cfg)
    cfg = load_config()
    cfg["ingest"]["max_total_declared_bytes"] = 2000
    with pytest.raises(IngestError, match="Declared"):
        ingest(FIX / "synthetic.epub", cfg)


def test_unknown_config_key_rejected(tmp_path):
    p = tmp_path / "o.json"
    p.write_text('{"ingest": {"nonsense": 1}}')
    with pytest.raises(ValueError, match="Unknown configuration key"):
        load_config(p)


def test_canonical_whitespace_policy():
    assert canonical("  a\t b\r\n c  ") == "a b c"
    assert canonical("a­b​c") == "abc"
    assert canonical("x\x00BR\x00 y") == "x\ny"
    assert canonical("a b") == "a b"


def test_named_entities_without_dtd_and_unknown_entity_rejected():
    root = parse_xml(b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://x/y.dtd"><p>a&nbsp;b&amp;c</p>', "t")
    assert root.text == "a b&c"
    with pytest.raises(IngestError, match="Unknown named entity"):
        parse_xml(b"<p>&notarealentity;</p>", "t")
