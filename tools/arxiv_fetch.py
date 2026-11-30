# /// script
# requires-python = ">=3.14"
# dependencies = ["pypdf>=7.2"]
# ///
"""Fetch an arXiv PDF and extract a local paper profile fixture.

This is a local corpus-building tool, not part of the benchmark runtime. It downloads the
PDF, extracts page text and the PDF outline, and writes a JSON artifact. Do not commit the
artifact unless the paper license and your rights review allow it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from pypdf import PdfReader


def _download(paper_id: str, destination: Path) -> Path:
    url = f"https://arxiv.org/pdf/{paper_id}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "kvcs-bench/0.1 (paper profile ingest)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        destination.write_bytes(response.read())
    return destination


def _flatten_outline(reader: PdfReader, items: list[Any], depth: int = 0) -> list[dict[str, Any]]:
    outline: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, list):
            outline.extend(_flatten_outline(reader, item, depth + 1))
            continue
        try:
            page = reader.get_destination_page_number(item) + 1
        except Exception:
            page = None
        outline.append(
            {
                "title": str(getattr(item, "title", "")),
                "page": page,
                "depth": depth,
            }
        )
    return outline


def build_fixture(paper_id: str, pdf_path: Path) -> dict[str, Any]:
    """Extract metadata, outline, and page blocks from a PDF.

    Args:
        paper_id: arXiv ID, for example ``2210.02534``.
        pdf_path: Path to the downloaded PDF.

    Returns:
        A JSON-serializable paper fixture with page-level blocks.
    """
    reader = PdfReader(str(pdf_path))
    metadata = reader.metadata or {}
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        pages.append(
            {
                "block_id": f"p{index}",
                "page": index,
                "text": text,
                "char_start": 0,
                "char_end": len(text),
                "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
        )
    return {
        "paper_id": paper_id,
        "arxiv_id": str(metadata.get("/arXivID", "")),
        "title": str(metadata.get("/Title", "")),
        "authors": str(metadata.get("/Author", "")),
        "license": str(metadata.get("/License", "")),
        "doi": str(metadata.get("/DOI", "")),
        "page_count": len(pages),
        "outline": _flatten_outline(reader, reader.outline or []),
        "blocks": pages,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paper_id", help="arXiv ID, e.g. 2210.02534")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write the full fixture JSON here. Omit to print only a summary.",
    )
    parser.add_argument(
        "--pdf",
        type=Path,
        default=None,
        help="Use an existing PDF instead of downloading.",
    )
    args = parser.parse_args(argv)

    if args.pdf is not None:
        pdf_path = args.pdf
        temporary = None
    else:
        temporary = tempfile.TemporaryDirectory(prefix="arxiv-")
        pdf_path = _download(args.paper_id, Path(temporary.name) / f"{args.paper_id}.pdf")

    fixture = build_fixture(args.paper_id, pdf_path)
    summary = {
        "paper_id": fixture["paper_id"],
        "title": fixture["title"],
        "license": fixture["license"],
        "page_count": fixture["page_count"],
        "outline_count": len(fixture["outline"]),
    }
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(fixture, indent=2, ensure_ascii=False), encoding="utf-8")
        summary["out"] = str(args.out)
    sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    if temporary is not None:
        temporary.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
