# arXiv tooling

## Current MCP status

The arXiv MCP works for metadata:

- `search_papers` works.
- `export_citations` works.

The full-text tools currently fail with a storage error:

```text
[Errno 13] Permission denied: '/mnt/data'
```

`/mnt/data` does not exist and `/mnt` is root-owned. The MCP server is started with
`--storage-path /mnt/data/Papers`; another process uses the writable
`/srv/static/Papers`, but tool calls still route to the broken instance.

Do not treat the MCP as a reliable full-text source until its storage path is fixed.

## Python fallback

`arxiv_fetch.py` is a PEP 723 script: `uv` supplies `pypdf` without adding a repository
dependency.

```sh
uv run tools/arxiv_fetch.py 2210.02534 --out /tmp/arxiv-2210.02534.json
```

It downloads `https://arxiv.org/pdf/<id>`, extracts page text and the PDF outline with
`pypdf`, and writes a local JSON artifact. The artifact contains paper text: do not commit
it unless the paper license and a rights review allow redistribution.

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

- Use the MCP for search and BibTeX while it works.
- Use `arxiv_fetch.py` or `curl` + `pdftotext` for local full-text extraction.
- Extract to `/tmp` or the app data directory; never commit paper text, PDFs, or derived
  fixtures without a license review.
- For a real corpus, persist only spans, hashes, and metadata in the repository; keep the
  text in a local content store.
