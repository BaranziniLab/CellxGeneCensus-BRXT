---
name: cellxgene-census-access
description: "How to call CellxGeneCensusAgent's tools: CELLxGENE Census releases, datasets, cell counts, cell metadata and per-group expression summaries, plus the curation API."
---

# Calling CellxGeneCensusAgent

This skill says how to call the CellxGeneCensusAgent extension's tools. For the analysis itself
(QC, clustering, annotation, differential expression), use the BAAM skill `single-cell`.
CellxGeneCensusAgent replaces SingleCellOmicsAgent.

The CELLxGENE Census is a TileDB-SOMA store of standardised single-cell data (human, mouse and
other organisms) on a public bucket. The tools read it through the `cellxgene-census` library;
no key is needed. Pin `census_version` (a release date such as `2025-11-08`) when results must
be reproducible; `stable` moves with each long-term release.

## Tools, cheapest first

- `cellxgene_census_versions`: the releases and what `stable` and `latest` point to.
- `cellxgene_summary_counts`: precomputed counts by `cell_type`, `tissue`, `tissue_general`,
  `disease`, `assay`, `sex` and more. No cells are scanned; start here for "how many".
- `cellxgene_datasets`: datasets in the release, largest first, filtered by text in the title
  or collection name. Use the `dataset_id` in filters.
- `cellxgene_cell_counts`: counts of cells matching `obs_filter`, grouped by up to four columns.
  The scan stops at `max_cells`; `complete: false` means the counts are a lower bound.
- `cellxgene_cell_metadata`: up to 5,000 metadata rows for matching cells.
- `cellxgene_expression_summary`: for up to 50 genes and the cells matching `obs_filter`, per
  group: cells, cells expressing, fraction expressing, mean raw count and mean log1p counts per
  10k. It refuses when more than `max_cells` cells match (default 20,000, at most 50,000): narrow
  the filter with a `dataset_id`, `tissue` or `cell_type`.
- `cellxgene_status` and `cellxgene_get` read the CELLxGENE Discover curation API, for example
  `/curation/v1/collections` or `/curation/v1/collections/<collection_id>`.

## Filters

`obs_filter` is a SOMA value filter over cell metadata columns, for example
`tissue_general == 'lung' and disease == 'normal' and is_primary_data == True`, or
`cell_type in ['B cell', 'T cell'] and dataset_id == '<id>'`. Add `is_primary_data == True`
to count each cell once across datasets. Common columns: `dataset_id`, `assay`, `cell_type`,
`tissue`, `tissue_general`, `disease`, `sex`, `development_stage`, `donor_id`,
`self_reported_ethnicity`, `suspension_type`, `is_primary_data`, `raw_sum`, `nnz`.

## Rules

- Never pull a whole tissue's matrix. Summaries here are for orientation; for a full analysis,
  download one dataset's H5AD from CELLxGENE Discover with the Developer shell and follow
  `single-cell`.
- Report the Census version, the exact filter and the dataset ids, and cite the datasets you
  use (CC BY 4.0).
- On Windows the Census library is not available; the curation API tools still work.
- This extension holds no credential and runs no command.
