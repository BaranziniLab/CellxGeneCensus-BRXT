# CELLxGENE Census

A Biorouter extension for CELLxGENE Census.

Query the CELLxGENE Census of single-cell data with the cellxgene-census library: releases, datasets, cell counts, cell metadata and per-group gene expression summaries with size caps, plus the CELLxGENE Discover curation API. Replaces Single Cell Omics. No key needed.

Current version: **0.2.1**

The CELLxGENE Census is a TileDB-SOMA store, not a REST API, so the 0.1.0 adapter could reach only the curation API. This release adds typed Census tools on `cellxgene-census` 1.18.0 (MIT): `cellxgene_census_versions`, `cellxgene_summary_counts`, `cellxgene_datasets`, `cellxgene_cell_counts`, `cellxgene_cell_metadata` and `cellxgene_expression_summary`, every one bounded by a row or cell cap. It replaces Single Cell Omics. The Census library publishes no Windows build; there the curation API tools still work.

This is a Biorouter extension (a `.brxt` bundle) built on the BRXT adapter kit
1.0.1. Install it from BAAM in Biorouter, or from a file:

```bash
biorouter extension install dist/cellxgenecensusagent.brxt
```

## Tools

- `cellxgene_status`: shows which targets are configured, their routes and which settings are present. It never shows a value and makes no network call.
- `cellxgene_get`: reads from a target. It sends `GET`, or `POST` on routes declared as reads, and is marked read only, so Biorouter's Smart approval runs it without asking.

## Targets

| Target | Base URL | Credential | Reads | Writes |
| --- | --- | --- | --- | --- |
| `curation` | `https://api.cellxgene.cziscience.com` | none | GET `/curation/v1/**` | none |

## Settings

| Variable | Required | Secret | Purpose |
| --- | --- | --- | --- |
| `CELLXGENE_CENSUS_VERSION` | no | no | Census release the tools read when a call names none: stable (default), latest, or a release date such as 2025-11-08 |
| `CELLXGENE_LOG_LEVEL` | no | no | Logging level |

## How it protects your credentials

- Each credential is attached only to requests for its own target's host. A full URL
  that names another host, a path starting with `//`, plain `http` and a redirect to
  another host are all refused, so a prompt that names a URL cannot move a key off
  the service it belongs to.
- Reads use `GET`, or `POST` on the routes declared as reads. Writes go through a
  separate tool that Biorouter asks you to approve every time, and only to declared
  routes.
- The extension never runs a local command. Use Biorouter's Developer shell for that.
- Credential values never appear in tool results, error messages or logs.

## Develop and release

```bash
uv sync
uv run python -m unittest discover -s tests -v   # contract tests and leak suite
uv run python scripts/build_brxt.py               # writes dist/cellxgenecensusagent.brxt and SHA256SUMS
uv run python scripts/version.py X.Y.Z            # moves every version string together
```

Push a tag `vX.Y.Z` equal to the manifest version to publish a release. The release
workflow refuses any other tag. Do not edit `src/cellxgenecensusagent/_kit/` or `tests/kit_testing/`:
they are vendored from the kit in the Biorouter repository
(`scripts/brxt-adapter-kit/`, documented in `docs/extensions/brxt-adapter-kit.md`).

## Provenance and credits

Made by the Baranzini Lab (Wanjun Gu, UCSF).

Original work of the Baranzini Lab.

### Sources

| Source | Version | Licence | Credit |
| --- | --- | --- | --- |
| [cellxgene-census](https://github.com/chanzuckerberg/cellxgene-census) | 1.18.0 | MIT | Chan Zuckerberg Initiative |
| [tiledbsoma](https://github.com/single-cell-data/TileDB-SOMA) | 2.3.0 | MIT | The Chan Zuckerberg Initiative Foundation and TileDB, Inc. |
| [fastmcp](https://github.com/PrefectHQ/fastmcp) | 4.2.4 | Apache-2.0 | Prefect |
| [httpx](https://github.com/encode/httpx) | 0.28.1 | BSD-3-Clause | Encode OSS Ltd |
| [pydantic](https://github.com/pydantic/pydantic) | 2.13.4 | MIT | Pydantic Services Inc. and individual contributors |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | 2.3.0 | MIT | Anthropic, PBC |

### Data and service credits

- The [CZ CELLxGENE Discover Census](https://chanzuckerberg.github.io/cellxgene-census/) is credited to CZ CELLxGENE Discover and the authors of each dataset. Its data licence is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cite the individual studies used and CZI Single-Cell Biology et al., *CZ CELLxGENE Discover*, bioRxiv (2023), [doi:10.1101/2023.10.30.563174](https://doi.org/10.1101/2023.10.30.563174).
- Chan Zuckerberg Initiative is credited for the CELLxGENE curation API. The [CZ CELLxGENE site terms](https://cellxgene.cziscience.com/tos), effective January 1, 2026 and reviewed November 29, 2026, identify Chan Zuckerberg Biohub Inc. for the site. Those terms do not name the API host.

Curated and organized by Wanjun Gu, Baranzini Lab, UCSF.

## License

Apache-2.0. See `LICENSE` and `NOTICE`.
