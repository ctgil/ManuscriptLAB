"""Read-only, in-memory EPUB 2/3 ingestion with archive and XML safety limits.

Policy summary (see docs/runbook.md and DECISIONS.md):
* Archive members are read into memory with bounded reads; nothing is extracted to disk.
* Reject: duplicate entries, unsafe paths, encrypted members, DRM (rights.xml / non-font
  encryption), external resources in the manifest, DTD internal subsets, ENTITY declarations,
  oversized members/archives, malformed XML.
* Named HTML entities are converted to numeric references by a fixed table before parsing;
  no DTD is ever loaded.
* Reading order = OPF linear spine. Non-linear, navigation, front/back matter (by explicit
  epub:type or OPF guide metadata), unsupported media types and text-free items are recorded
  as excluded sections with reasons.
* Canonical display text: XML whitespace runs (space, tab, CR, LF) collapse to one space and
  are stripped at block ends; <br> becomes "\\n"; soft hyphen and zero-width characters are
  removed. All other characters (curly quotes, NBSP, dashes, ellipses) are preserved exactly.
"""
from __future__ import annotations

import html.entities
import posixpath
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from .config import sha256_file, sha256_obj
from .document import (HEADING, PARAGRAPH, SCENE_BREAK, Block, Document, Section,
                       paragraph_id, section_id)


class IngestError(ValueError):
    """Input rejected or unreadable. Never treated as an empty successful review."""


XHTML_TYPES = {"application/xhtml+xml", "text/html"}
FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
SKIP_TAGS = {"script", "style", "svg", "math", "nav", "head", "rt", "rp", "object", "iframe",
             "template", "noscript", "aside"}
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "pre", "dt", "dd", "blockquote",
              "div", "section", "article", "body", "figcaption", "caption", "td", "th",
              "header", "footer", "main", "ul", "ol", "dl", "table", "tr", "tbody", "thead",
              "figure", "hgroup", "address", "center"}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
XML_WS = re.compile(r"[ \t\r\n]+")
REMOVED_CHARS = dict.fromkeys(map(ord, "­​‌‍⁠﻿"), None)
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
EPUB_NS = "http://www.idpf.org/2007/ops"


def local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _safe_member_name(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    parts = name.split("/")
    return ".." not in parts


def resolve_href(base_dir: str, target: str) -> str:
    u = urlsplit(target)
    if u.scheme or u.netloc or u.query:
        raise IngestError(f"External or unsupported resource reference: {target!r}")
    p = posixpath.normpath(posixpath.join(base_dir, unquote(u.path)))
    if p in (".", "..") or p.startswith(("../", "/")):
        raise IngestError(f"Unsafe path in EPUB reference: {target!r}")
    return p


def _entity_sub(m: re.Match) -> bytes:
    name = m.group(1).decode("ascii")
    if name in XML_ENTITIES:
        return m.group(0)
    cp = html.entities.name2codepoint.get(name)
    if cp is None:
        raise IngestError(f"Unknown named entity &{name};")
    return f"&#{cp};".encode("ascii")


def parse_xml(data: bytes, name: str) -> ET.Element:
    if re.search(rb"<!\s*ENTITY", data, re.I):
        raise IngestError(f"ENTITY declarations are not permitted: {name}")
    m = re.search(rb"<!DOCTYPE[^>\[]*(\[)?", data, re.I)
    if m:
        if m.group(1):
            raise IngestError(f"DTD internal subset is not permitted: {name}")
        data = data[:m.start()] + re.sub(rb"^<!DOCTYPE[^>]*>", b"", data[m.start():], flags=re.I)
    if re.search(rb"<!\s*DOCTYPE", data, re.I):
        raise IngestError(f"Multiple DOCTYPE declarations: {name}")
    data = re.sub(rb"&([A-Za-z][A-Za-z0-9]{0,31});", _entity_sub, data)
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise IngestError(f"Malformed XML in {name}: {exc}") from None


class _Archive:
    def __init__(self, z: zipfile.ZipFile, limits: dict):
        self.z = z
        self.limits = limits
        self.read_total = 0
        infos = z.infolist()
        if len(infos) > limits["max_entries"]:
            raise IngestError(f"Archive has {len(infos)} entries (limit {limits['max_entries']})")
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise IngestError("Archive contains duplicate entry names")
        for i in infos:
            if not _safe_member_name(i.filename):
                raise IngestError(f"Unsafe archive entry name: {i.filename!r}")
            if i.flag_bits & 0x1:
                raise IngestError(f"Encrypted archive entry: {i.filename}")
        declared = sum(i.file_size for i in infos)
        if declared > limits["max_total_declared_bytes"]:
            raise IngestError(f"Declared expanded size {declared} exceeds limit")
        self.names = set(names)
        self.first = names[0] if names else None

    def read(self, name: str) -> bytes:
        if name not in self.names:
            raise IngestError(f"Referenced member missing from archive: {name}")
        info = self.z.getinfo(name)
        cap = self.limits["max_member_bytes"]
        if info.file_size > cap:
            raise IngestError(f"Member exceeds size limit: {name}")
        with self.z.open(info) as f:
            data = f.read(cap + 1)
        if len(data) > cap:
            raise IngestError(f"Member exceeds size limit when read: {name}")
        self.read_total += len(data)
        if self.read_total > self.limits["max_total_read_bytes"]:
            raise IngestError("Total text/XML read exceeds limit")
        return data


def _text_of(e: ET.Element, out: list[str]) -> None:
    """Visible inline text of an element (recursive), br -> newline marker."""
    tag = local(e.tag)
    if tag in SKIP_TAGS:
        return
    if tag == "br":
        out.append("\x00BR\x00")
    elif tag == "img":
        pass
    if e.text and tag not in SKIP_TAGS:
        out.append(e.text)
    for c in e:
        _text_of(c, out)
        if c.tail:
            out.append(c.tail)


def canonical(raw: str) -> str:
    raw = raw.translate(REMOVED_CHARS)
    parts = [XML_WS.sub(" ", p).strip() for p in raw.split("\x00BR\x00")]
    # Drop empty leading/trailing line segments created by stray <br>.
    while parts and not parts[0]:
        parts.pop(0)
    while parts and not parts[-1]:
        parts.pop()
    return "\n".join(parts)


def _has_block_child(e: ET.Element) -> bool:
    return any(local(c.tag) in BLOCK_TAGS or local(c.tag) == "hr" for c in e)


def _blocks(body: ET.Element, scene_re: re.Pattern) -> list[tuple[str, str]]:
    """Return ordered (kind, text) blocks for one XHTML body."""
    blocks: list[tuple[str, str]] = []

    def emit(kind: str, raw: str):
        t = canonical(raw)
        if not t:
            return
        if kind == PARAGRAPH and scene_re.match(t) and not any(ch.isalnum() for ch in t):
            kind = SCENE_BREAK
        blocks.append((kind, t))

    def visit(e: ET.Element):
        tag = local(e.tag)
        if tag in SKIP_TAGS:
            return
        if tag == "hr":
            blocks.append((SCENE_BREAK, "<hr>"))
            return
        if tag in HEADING_TAGS:
            buf: list[str] = []
            _text_of(e, buf)
            emit(HEADING, "".join(buf))
            return
        if tag in BLOCK_TAGS and _has_block_child(e):
            # Mixed container: direct text runs become their own blocks in document order.
            run: list[str] = [e.text or ""]
            for c in e:
                if local(c.tag) in BLOCK_TAGS or local(c.tag) in HEADING_TAGS or local(c.tag) == "hr":
                    emit(PARAGRAPH, "".join(run))
                    run = []
                    visit(c)
                    run.append(c.tail or "")
                else:
                    _text_of(c, run)
                    run.append(c.tail or "")
            emit(PARAGRAPH, "".join(run))
            return
        buf = []
        _text_of(e, buf)
        emit(PARAGRAPH, "".join(buf))

    visit(body)
    return blocks


def _epub_types(e: ET.Element) -> set[str]:
    v = e.attrib.get(f"{{{EPUB_NS}}}type", "")
    return {t.split(":")[-1] for t in v.split()}


def ingest(path: Path, cfg: dict) -> Document:
    limits = cfg["ingest"]
    path = Path(path)
    if not path.is_file():
        raise IngestError(f"Input is not a file: {path}")
    digest = sha256_file(path)
    warnings: list[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise IngestError(f"Not a readable ZIP/EPUB archive: {exc}") from None
    with zf as z:
        arc = _Archive(z, limits)
        if "META-INF/rights.xml" in arc.names:
            raise IngestError("DRM rights metadata present (META-INF/rights.xml); not supported")
        if "mimetype" in arc.names:
            if arc.read("mimetype").strip() != b"application/epub+zip":
                raise IngestError("mimetype member is not application/epub+zip")
            if arc.first != "mimetype":
                warnings.append("mimetype is not the first archive entry")
        else:
            warnings.append("mimetype member missing")
        encrypted: set[str] = set()
        if "META-INF/encryption.xml" in arc.names:
            enc = parse_xml(arc.read("META-INF/encryption.xml"), "META-INF/encryption.xml")
            for ed in (e for e in enc.iter() if local(e.tag) == "EncryptedData"):
                alg = next((m.attrib.get("Algorithm", "") for m in ed.iter() if local(m.tag) == "EncryptionMethod"), "")
                uri = next((c.attrib.get("URI", "") for c in ed.iter() if local(c.tag) == "CipherReference"), "")
                if alg not in FONT_OBFUSCATION:
                    raise IngestError("Encrypted/DRM content (META-INF/encryption.xml) is not supported")
                encrypted.add(resolve_href("", uri))
            if encrypted:
                warnings.append(f"{len(encrypted)} obfuscated font resource(s) ignored")
        container = parse_xml(arc.read("META-INF/container.xml"), "META-INF/container.xml")
        rootfile = next((e.attrib.get("full-path") for e in container.iter() if local(e.tag) == "rootfile"), None)
        if not rootfile:
            raise IngestError("container.xml has no rootfile")
        opf_path = resolve_href("", rootfile)
        opf = parse_xml(arc.read(opf_path), opf_path)
        opf_dir = posixpath.dirname(opf_path)
        title = next((("".join(e.itertext())).strip() for e in opf.iter() if local(e.tag) == "title"), None)
        language = next((("".join(e.itertext())).strip() for e in opf.iter() if local(e.tag) == "language"), None)
        manifest: dict[str, dict] = {}
        for e in opf.iter():
            if local(e.tag) == "item":
                iid = e.attrib.get("id")
                if not iid or iid in manifest:
                    raise IngestError(f"Missing or duplicate manifest id: {iid!r}")
                href = e.attrib.get("href", "")
                if urlsplit(href).scheme or urlsplit(href).netloc:
                    raise IngestError(f"External manifest resource not permitted: {href!r}")
                manifest[iid] = {"path": resolve_href(opf_dir, href), "media_type": e.attrib.get("media-type", ""),
                                 "properties": set(e.attrib.get("properties", "").split())}
        guide_excluded: dict[str, str] = {}
        for e in opf.iter():
            if local(e.tag) == "reference":
                t = e.attrib.get("type", "").lower()
                if t in limits["excluded_guide_types"] and e.attrib.get("href"):
                    guide_excluded[resolve_href(opf_dir, e.attrib["href"].split("#")[0])] = t
        spine = [e for e in opf.iter() if local(e.tag) == "itemref"]
        if not spine:
            raise IngestError("OPF spine is empty")
        scene_re = re.compile(limits["scene_break_pattern"])
        excluded_types = set(limits["excluded_epub_types"])
        sections: list[Section] = []
        for n, ref in enumerate(spine, 1):
            sid = section_id(n)
            idref = ref.attrib.get("idref", "")
            item = manifest.get(idref)
            if item is None:
                raise IngestError(f"Spine itemref {idref!r} not in manifest")
            mpath = item["path"]

            def excluded(reason: str, heading=None, blocks=None):
                sections.append(Section(sid, n, mpath, idref, heading, "excluded", False, reason, blocks or []))

            if ref.attrib.get("linear", "yes").lower() == "no":
                excluded("non-linear spine item")
                continue
            if "nav" in item["properties"]:
                excluded("navigation document")
                continue
            if item["media_type"] not in XHTML_TYPES:
                excluded(f"unsupported media type {item['media_type']!r}")
                continue
            if mpath in encrypted:
                raise IngestError(f"Spine item is encrypted: {mpath}")
            root = parse_xml(arc.read(mpath), mpath)
            body = next((e for e in root.iter() if local(e.tag) == "body"), None)
            if body is None:
                excluded("no XHTML body")
                continue
            types = _epub_types(body)
            for e in body.iter():
                if local(e.tag) in {"section", "div", "article"}:
                    types |= _epub_types(e)
                    break
            raw_blocks = _blocks(body, scene_re)
            blocks = [Block(paragraph_id(sid, k), sid, k, kind, text) for k, (kind, text) in enumerate(raw_blocks, 1)]
            heading = next((b.text for b in blocks if b.kind == HEADING), None)
            if types & excluded_types:
                excluded("non-narrative epub:type " + ",".join(sorted(types & excluded_types)), heading, blocks)
                continue
            if mpath in guide_excluded:
                excluded(f"non-narrative OPF guide type {guide_excluded[mpath]}", heading, blocks)
                continue
            if not any(b.kind == PARAGRAPH for b in blocks):
                excluded("no prose text (image-only, empty or heading-only)", heading, blocks)
                if any(local(e.tag) in {"img", "image", "svg"} for e in body.iter()):
                    warnings.append(f"{sid} ({mpath}) contains images only; images are not analyzed")
                continue
            role = "bodymatter" if types & {"bodymatter", "chapter", "part", "prologue", "epilogue", "division", "volume"} else "unknown"
            sections.append(Section(sid, n, mpath, idref, heading, role, True, None, blocks))
    if not any(s.included for s in sections):
        raise IngestError("No narrative prose extracted from the linear spine; this is not a successful empty review")
    return Document(source_name=path.name, sha256=digest, opf_path=opf_path, title=title, language=language,
                    sections=sections, warnings=warnings,
                    ingest_config_sha256=sha256_obj(cfg["ingest"]))


def inventory(doc: Document) -> dict:
    """Source inventory with counts; word counts use a simple whitespace definition here
    (analyzer word counts are reported separately by each analyzer)."""
    inc = doc.included_sections()
    paras = [b for s in inc for b in s.blocks if b.kind == PARAGRAPH]
    return {
        "sections_total": len(doc.sections),
        "sections_included": len(inc),
        "sections_excluded": [{"section_id": s.section_id, "member_path": s.member_path, "heading": s.heading,
                               "reason": s.exclusion_reason,
                               "blocks": len(s.blocks)} for s in doc.sections if not s.included],
        "included": [{"section_id": s.section_id, "member_path": s.member_path, "heading": s.heading, "role": s.role,
                      "paragraphs": sum(1 for b in s.blocks if b.kind == PARAGRAPH),
                      "headings": sum(1 for b in s.blocks if b.kind == HEADING),
                      "scene_breaks": sum(1 for b in s.blocks if b.kind == SCENE_BREAK)} for s in inc],
        "paragraphs": len(paras),
        "whitespace_words": sum(len(b.text.split()) for b in paras),
        "warnings": list(doc.warnings),
    }
