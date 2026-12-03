# arXiv tooling

## Current MCP status

The arXiv MCP is now fully usable with `--storage-path $ARXIV_STORAGE_PATH`:

| Tool                        | Status     | Notes                                                             |
| --------------------------- | ---------- | ----------------------------------------------------------------- |
| `search_papers`             | works      | metadata and abstracts                                            |
| `download_paper`            | works      | fetches the HTML endpoint and stores `<id>.md` + `<id>.meta.json` |
| `read_paper`                | works      | requires a prior `download_paper`                                 |
| `get_paper_outline`         | works      | coarse HTML headings; low quality for some papers                 |
| `list_paper_latex_sections` | works      | best section outline for paper profiles                           |
| `get_paper_latex_section`   | works      | LaTeX section text, theorem/lemma friendly                        |
| `get_paper_latex`           | works      | full LaTeX source in chunks                                       |
| `export_citations`          | works      | BibTeX from authoritative metadata                                |
| `citation_graph`            | not tested | Semantic Scholar; may rate-limit                                  |

For a paper profile, prefer the LaTeX path:

```text
download_paper(paper_id)
list_paper_latex_sections(paper_id)
get_paper_latex_section(paper_id, section_id)
```

The HTML outline can mislabel sections (for example, `ApplyInverseUpdate` instead of a
real heading, or duplicate `References`). The LaTeX section list is materially better.

## Storage layout

Canonical files stay flat because the MCP resolves exactly `<storage-path>/<id>.md`:

```text
$ARXIV_STORAGE_PATH/
├── 2210.02534.md
├── 2210.02534.meta.json
└── catalog/
    ├── README.md
    ├── index.json
    └── knowledge-graphs/
        ├── 2210.02534.md -> ../../2210.02534.md
        └── 2210.02534.meta.json -> ../../2210.02534.meta.json
```

`catalog/` is a human-facing classification layer. Do not move the canonical files; the
MCP only globs the storage root.

## Python fallback

`arxiv_fetch.py` is a PEP 723 script: `uv` supplies `pypdf` without adding a repository
dependency.

```sh
uv run tools/arxiv_fetch.py 2210.02534 --out /tmp/arxiv-2210.02534.json
```

It downloads `https://arxiv.org/pdf/<id>`, extracts page text and the PDF outline with
`pypdf`, and writes a local JSON artifact. The artifact contains paper text: do not commit
it unless the paper license and a rights review allow redistribution.

Use the Python path when you need:

- offline or batch processing;
- PDF metadata and page-level text;
- a fallback when the MCP storage is unavailable.

Tested on Linux/NixOS:

| Tool                              | Status              | Notes                                                                                   |
| --------------------------------- | ------------------- | --------------------------------------------------------------------------------------- |
| `curl https://arxiv.org/pdf/<id>` | works               | direct PDF download; the export API can return HTTP 429                                 |
| `pdftotext` / `pdfinfo` (poppler) | works               | fast page text and metadata                                                             |
| `pypdf`                           | works               | pure Python, page text and outline; no native library needed                            |
| `pymupdf` / `pymupdf4llm`         | fails on NixOS here | wheel needs `libstdc++.so.6`; use `nix shell nixpkgs#python3Packages.pymupdf` if needed |
| `arxiv` PyPI package              | rate-limited        | metadata API returned HTTP 429; use the MCP search or direct PDF URL                    |
| `requests` / `beautifulsoup4`     | not installed       | use `uv run --with requests --with beautifulsoup4` for the arXiv HTML version           |

## Recommendation

- Use the MCP LaTeX section tools for the paper profile: they preserve section structure
  and are the best source for theorem/lemma blocks.
- Use `arxiv_fetch.py` or `curl` + `pdftotext` for offline/batch extraction and as a
  fallback.
- Extract to `/tmp` or `references/`; never commit paper text, PDFs, or derived fixtures
  without a license review.
- For a real corpus, persist only spans, hashes, and metadata in the repository; keep the
  text in a local content store.
