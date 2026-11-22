# CellxGeneCensusAgent

Query the CELLxGENE Census of single-cell data with the cellxgene-census library: releases, datasets, cell counts, cell metadata and per-group gene expression summaries with size caps, plus the CELLxGENE Discover curation API. Replaces SingleCellOmicsAgent. No key needed.

Current version: **0.2.0**

The CELLxGENE Census is a TileDB-SOMA store, not a REST API, so the 0.1.0 adapter could reach only the curation API. This release adds typed Census tools on `cellxgene-census` 1.18.0 (MIT): `cellxgene_census_versions`, `cellxgene_summary_counts`, `cellxgene_datasets`, `cellxgene_cell_counts`, `cellxgene_cell_metadata` and `cellxgene_expression_summary`, every one bounded by a row or cell cap. It replaces SingleCellOmicsAgent. The Census library publishes no Windows build; there the curation API tools still work.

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

## License

Apache-2.0. See `LICENSE` and `NOTICE`.
