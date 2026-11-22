# brxt-kit: allow-direct-network the cellxgene-census and tiledbsoma libraries read the public CELLxGENE Census release directory and its anonymous S3 bucket; no credential or setting other than the Census version is sent
"""Typed CELLxGENE Census tools on the cellxgene-census library (MIT).

The Census is a TileDB-SOMA store on a public S3 bucket, not a REST API, so these tools read it
through the cellxgene-census and tiledbsoma libraries. Every read is bounded: a scan stops once it
has seen max_cells cells, and expression is summarised per gene and group instead of returned as a
matrix. Filters are SOMA value filters, which tiledbsoma parses as comparisons; nothing is evaluated
as code. The libraries publish no Windows wheels, so on Windows these tools say so and the curation
API tools still work.
"""

import json
import os
import re
import threading
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import TextContent, ToolAnnotations
from pydantic import Field

DEFAULT_VERSION_ENV = "CELLXGENE_CENSUS_VERSION"
MAX_SCAN = 5_000_000
MAX_ROWS = 5000
MAX_GENES = 50
MAX_EXPRESSION_CELLS = 50_000
MAX_FILTER_CHARS = 2000
GENE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,39}$")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VERSION = re.compile(r"^(stable|latest|\d{4}-\d{2}-\d{2})$")
DEFAULT_COLUMNS = ["dataset_id", "assay", "cell_type", "tissue", "tissue_general", "disease", "sex", "development_stage", "donor_id", "is_primary_data"]


def _result(payload: Any) -> ToolResult:
    return ToolResult(content=[TextContent(type="text", text=json.dumps(payload, indent=2, ensure_ascii=False, default=str))])


def _ann(title: str) -> ToolAnnotations:
    return ToolAnnotations(title=title, readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)


class CensusUnavailable(Exception):
    pass


def _library():
    try:
        import cellxgene_census
        import tiledbsoma
    except ImportError:
        raise CensusUnavailable(
            "The cellxgene-census library is not installed on this platform (its tiledbsoma dependency publishes no "
            "Windows build). The curation API tools (cellxgene_get) still work."
        ) from None
    return cellxgene_census, tiledbsoma


def default_version() -> str:
    value = (os.getenv(DEFAULT_VERSION_ENV) or "").strip() or "stable"
    if not VERSION.fullmatch(value):
        raise ToolError(f"{DEFAULT_VERSION_ENV} must be stable, latest or a release date such as 2025-11-08.")
    return value


class Census:
    """Opens one Census version and keeps it open; one call at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[str, Any] = {}
        self._builds: dict[str, Optional[str]] = {}

    def handle(self, version: str):
        cellxgene_census, _ = _library()
        if version not in self._open:
            self._open[version] = cellxgene_census.open_soma(census_version=version)
        return self._open[version]

    def run(self, version: Optional[str], action):
        version = version or default_version()
        if not VERSION.fullmatch(version):
            raise ToolError("census_version must be stable, latest or a release date such as 2025-11-08.")
        with self._lock:
            census = self.handle(version)
            payload = action(census, version)
            build = self.release_build(version)
            if isinstance(payload, dict) and build:
                payload = {"census_release_build": build, **payload}
            return payload

    def release_build(self, version: str) -> Optional[str]:
        if version not in self._builds:
            try:
                cellxgene_census, _ = _library()
                self._builds[version] = (cellxgene_census.get_census_version_description(version) or {}).get("release_build")
            except Exception:
                self._builds[version] = None
        return self._builds[version]


# ---------------------------------------------------------------- pure helpers (unit tested)

def check_filter(text: Optional[str]) -> Optional[str]:
    if text is None or not text.strip():
        return None
    if len(text) > MAX_FILTER_CHARS:
        raise ToolError(f"The filter is longer than {MAX_FILTER_CHARS} characters.")
    return text.strip()


def check_columns(columns: Iterable[str], available: Iterable[str], what: str) -> list[str]:
    available = set(available)
    out = []
    for c in columns:
        if not NAME.fullmatch(c) or c not in available:
            raise ToolError(f"{c!r} is not a {what} column. Columns: {', '.join(sorted(available))}.")
        out.append(c)
    return out


def gene_filter(genes: list[str]) -> str:
    bad = [g for g in genes if not GENE.fullmatch(g)]
    if bad:
        raise ToolError(f"These are not gene symbols or Ensembl ids: {bad}.")
    field = "feature_id" if all(g.upper().startswith(("ENSG", "ENSMUSG")) for g in genes) else "feature_name"
    return f"{field} in [{', '.join(repr(g) for g in genes)}]"


def count_batches(batches: Iterable[Any], group_by: list[str], max_cells: int) -> dict[str, Any]:
    """Aggregate Arrow record batches of obs into counts per group, stopping after max_cells rows."""
    counts: Counter = Counter()
    seen = 0
    truncated = False
    for batch in batches:
        columns = [batch.column(c).to_pylist() for c in group_by] if group_by else []
        n = batch.num_rows
        take = min(n, max_cells - seen)
        if group_by:
            counts.update(zip(*(col[:take] for col in columns)))
        seen += take
        if take < n or seen >= max_cells:
            truncated = take < n or _has_more(batches)
            break
    groups = [{**dict(zip(group_by, key)), "cells": value} for key, value in counts.most_common()]
    return {"cells_counted": seen, "complete": not truncated, "groups": groups}


def _has_more(batches) -> bool:
    try:
        return next(iter(batches)) is not None
    except StopIteration:
        return False
    except Exception:
        return True


def summarise_expression(coo_tables: Iterable[Any], obs_index: dict[int, tuple], obs_raw_sum: dict[int, float],
                         var_names: dict[int, str]) -> list[dict[str, Any]]:
    """Per gene and group: cells, cells expressing, mean raw count, mean log1p(counts per 10k)."""
    import math

    group_cells: Counter = Counter(obs_index.values())
    sums: dict[tuple, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])  # (gene, group) -> [expressing, raw, log-norm]
    for table in coo_tables:
        rows = table.column("soma_dim_0").to_pylist()
        cols = table.column("soma_dim_1").to_pylist()
        vals = table.column("soma_data").to_pylist()
        for r, c, v in zip(rows, cols, vals):
            group = obs_index.get(r)
            if group is None or not v:
                continue
            acc = sums[(c, group)]
            acc[0] += 1
            acc[1] += v
            total = obs_raw_sum.get(r) or 0
            acc[2] += math.log1p(v * 1e4 / total) if total else 0.0
    out = []
    for gene_id, gene in sorted(var_names.items(), key=lambda kv: kv[1]):
        for group, n in sorted(group_cells.items(), key=lambda kv: (-kv[1], kv[0])):
            expressing, raw, lognorm = sums.get((gene_id, group), [0, 0.0, 0.0])
            out.append({"gene": gene, "group": list(group), "cells": n, "cells_expressing": expressing,
                        "fraction_expressing": round(expressing / n, 4) if n else 0.0,
                        "mean_raw_count": round(raw / n, 4) if n else 0.0,
                        "mean_log1p_cp10k": round(lognorm / n, 4) if n else 0.0})
    return out


# ---------------------------------------------------------------- the tools

def register(mcp: FastMCP) -> None:
    census = Census()

    def run(version, action):
        failure = None
        try:
            return _result(census.run(version, action))
        except ToolError:
            raise
        except CensusUnavailable as exc:
            failure = str(exc)
        except (ValueError, KeyError, TypeError) as exc:
            failure = f"The Census rejected the request: {str(exc)[:400]}"
        except Exception as exc:
            failure = f"The Census read failed ({type(exc).__name__}: {str(exc)[:300]})."
        raise ToolError(failure)

    def experiment(handle, organism: str):
        if not NAME.fullmatch(organism):
            raise ToolError("organism is a Census name such as homo_sapiens or mus_musculus.")
        available = list(handle["census_data"].keys())
        if organism not in available:
            raise ToolError(f"This Census has no {organism!r}. Organisms: {', '.join(sorted(available))}.")
        return handle["census_data"][organism]

    def cellxgene_census_versions() -> ToolResult:
        failure = None
        try:
            cellxgene_census, _ = _library()
            directory = cellxgene_census.get_census_version_directory()
            rows = []
            for name, desc in directory.items():
                desc = desc or {}
                rows.append({"version": name, "release_build": desc.get("release_build"), "release_date": desc.get("release_date"),
                             "flags": desc.get("flags"), "alias_of": desc.get("alias")})
            return _result({"default_version": default_version(), "versions": rows[:60]})
        except CensusUnavailable as exc:
            failure = str(exc)
        except Exception as exc:
            failure = f"Could not read the Census release directory ({type(exc).__name__})."
        raise ToolError(failure)

    mcp.tool(cellxgene_census_versions, name="cellxgene_census_versions",
             description="List CELLxGENE Census releases (stable, latest and dated builds) from the public release directory.",
             annotations=_ann("Census releases"))

    def cellxgene_datasets(
        text: Optional[str] = Field(default=None, max_length=200, description="Only datasets whose title or collection name contains this text (case insensitive)."),
        limit: int = Field(default=50, ge=1, le=1000),
        census_version: Optional[str] = Field(default=None, description="stable (default), latest or a release date."),
    ) -> ToolResult:
        def action(handle, version):
            table = handle["census_info"]["datasets"].read().concat().to_pandas()
            if text:
                needle = text.lower()
                mask = table["dataset_title"].str.lower().str.contains(needle, regex=False) | table["collection_name"].str.lower().str.contains(needle, regex=False)
                table = table[mask]
            keep = [c for c in ("dataset_id", "dataset_title", "collection_name", "collection_doi", "dataset_total_cell_count", "dataset_version_id") if c in table.columns]
            table = table.sort_values("dataset_total_cell_count", ascending=False) if "dataset_total_cell_count" in table.columns else table
            return {"census_version": version, "matches": int(len(table)), "returned": min(limit, len(table)),
                    "datasets": table[keep].head(limit).to_dict(orient="records")}
        return run(census_version, action)

    mcp.tool(cellxgene_datasets, name="cellxgene_datasets",
             description="List the datasets in a Census release, largest first, optionally only those whose title or collection name contains some text.",
             annotations=_ann("Census datasets"))

    def cellxgene_summary_counts(
        organism: str = Field(default="homo_sapiens", description="homo_sapiens or mus_musculus (or another organism the release holds)."),
        category: Optional[str] = Field(default=None, max_length=40, description="cell_type, tissue, tissue_general, disease, assay, sex, self_reported_ethnicity, suspension_type, or all."),
        label_contains: Optional[str] = Field(default=None, max_length=200, description="Only labels containing this text (case insensitive)."),
        limit: int = Field(default=50, ge=1, le=1000),
        census_version: Optional[str] = Field(default=None),
    ) -> ToolResult:
        def action(handle, version):
            table = handle["census_info"]["summary_cell_counts"].read().concat().to_pandas()
            table = table[table["organism"].str.lower().str.replace(" ", "_") == organism.lower()] if "organism" in table.columns else table
            if category:
                table = table[table["category"] == category]
            if label_contains:
                table = table[table["label"].str.lower().str.contains(label_contains.lower(), regex=False)]
            table = table.sort_values("total_cell_count", ascending=False)
            keep = [c for c in ("category", "label", "ontology_term_id", "total_cell_count", "unique_cell_count") if c in table.columns]
            return {"census_version": version, "organism": organism, "matches": int(len(table)),
                    "counts": table[keep].head(limit).to_dict(orient="records")}
        return run(census_version, action)

    mcp.tool(cellxgene_summary_counts, name="cellxgene_summary_counts",
             description="Precomputed Census cell counts by cell type, tissue, disease, assay and other categories, without scanning any cells. unique_cell_count excludes duplicate cells across datasets.",
             annotations=_ann("Census summary counts"))

    def cellxgene_cell_counts(
        obs_filter: str = Field(max_length=MAX_FILTER_CHARS, description="SOMA value filter on cell metadata, for example tissue_general == 'lung' and disease == 'normal' and is_primary_data == True."),
        group_by: list[str] = Field(default=["cell_type"], min_length=1, max_length=4, description="Cell metadata columns to count by."),
        organism: str = Field(default="homo_sapiens"),
        max_cells: int = Field(default=2_000_000, ge=1, le=MAX_SCAN, description="Stop after scanning this many cells; complete says whether every matching cell was counted."),
        top: int = Field(default=50, ge=1, le=2000, description="How many groups to return, largest first."),
        census_version: Optional[str] = Field(default=None),
    ) -> ToolResult:
        def action(handle, version):
            exp = experiment(handle, organism)
            cols = check_columns(group_by, exp.obs.schema.names, "cell metadata")
            batches = exp.obs.read(value_filter=check_filter(obs_filter), column_names=cols)
            out = count_batches(iter(batches), cols, max_cells)
            groups = out.pop("groups")
            return {"census_version": version, "organism": organism, "filter": obs_filter, "group_by": cols, **out,
                    "groups_found": len(groups), "groups": groups[:top]}
        return run(census_version, action)

    mcp.tool(cellxgene_cell_counts, name="cellxgene_cell_counts",
             description="Count Census cells that match a cell metadata filter, grouped by up to four columns. The scan stops at max_cells; use cellxgene_summary_counts for whole-Census totals.",
             annotations=_ann("Census cell counts"))

    def cellxgene_cell_metadata(
        obs_filter: str = Field(max_length=MAX_FILTER_CHARS, description="SOMA value filter on cell metadata, for example dataset_id == '...' and cell_type == 'B cell'."),
        columns: list[str] = Field(default=DEFAULT_COLUMNS, min_length=1, max_length=30, description="Cell metadata columns to return."),
        organism: str = Field(default="homo_sapiens"),
        limit: int = Field(default=100, ge=1, le=MAX_ROWS),
        census_version: Optional[str] = Field(default=None),
    ) -> ToolResult:
        def action(handle, version):
            exp = experiment(handle, organism)
            cols = check_columns(columns, exp.obs.schema.names, "cell metadata")
            rows: list[dict[str, Any]] = []
            more = False
            for batch in exp.obs.read(value_filter=check_filter(obs_filter), column_names=cols):
                need = limit - len(rows)
                rows.extend(batch.slice(0, need).to_pylist())
                if batch.num_rows > need:
                    more = True
                if len(rows) >= limit:
                    more = more or True
                    break
            return {"census_version": version, "organism": organism, "filter": obs_filter, "returned": len(rows),
                    "more_cells_match": more, "cells": rows}
        return run(census_version, action)

    mcp.tool(cellxgene_cell_metadata, name="cellxgene_cell_metadata",
             description=f"Return cell metadata rows (at most {MAX_ROWS}) for Census cells that match a filter.",
             annotations=_ann("Census cell metadata"))

    def cellxgene_expression_summary(
        genes: list[str] = Field(min_length=1, max_length=MAX_GENES, description="Gene symbols (feature_name) or Ensembl ids (feature_id)."),
        obs_filter: str = Field(max_length=MAX_FILTER_CHARS, description="SOMA value filter that selects the cells, for example tissue_general == 'lung' and cell_type == 'alveolar macrophage' and is_primary_data == True."),
        group_by: list[str] = Field(default=["cell_type"], max_length=3, description="Cell metadata columns to summarise by (may be empty)."),
        organism: str = Field(default="homo_sapiens"),
        max_cells: int = Field(default=20000, ge=1, le=MAX_EXPRESSION_CELLS, description="Refuse when more cells than this match; narrow the filter instead."),
        census_version: Optional[str] = Field(default=None),
    ) -> ToolResult:
        def action(handle, version):
            exp = experiment(handle, organism)
            cols = check_columns(group_by, exp.obs.schema.names, "cell metadata")
            obs_rows: dict[int, tuple] = {}
            raw_sum: dict[int, float] = {}
            want = ["soma_joinid", "raw_sum", *cols]
            for batch in exp.obs.read(value_filter=check_filter(obs_filter), column_names=want):
                ids = batch.column("soma_joinid").to_pylist()
                sums = batch.column("raw_sum").to_pylist()
                groups = list(zip(*(batch.column(c).to_pylist() for c in cols))) if cols else [()] * len(ids)
                for i, s, g in zip(ids, sums, groups):
                    obs_rows[i] = tuple(g); raw_sum[i] = s
                if len(obs_rows) > max_cells:
                    raise ToolError(f"More than {max_cells} cells match this filter. Narrow it (add a dataset_id, tissue or cell_type), or raise max_cells up to {MAX_EXPRESSION_CELLS}.")
            if not obs_rows:
                return {"census_version": version, "organism": organism, "filter": obs_filter, "cells": 0, "genes": [], "summary": []}
            var = exp.ms["RNA"].var.read(value_filter=gene_filter(genes), column_names=["soma_joinid", "feature_id", "feature_name"]).concat().to_pylist()
            var_names = {v["soma_joinid"]: f"{v['feature_name']} ({v['feature_id']})" for v in var}
            missing = sorted(set(genes) - {v["feature_name"] for v in var} - {v["feature_id"] for v in var})
            coo = exp.ms["RNA"].X["raw"].read((sorted(obs_rows), sorted(var_names))).tables() if var_names else []
            summary = summarise_expression(coo, obs_rows, raw_sum, var_names)
            return {"census_version": version, "organism": organism, "filter": obs_filter, "group_by": cols,
                    "cells": len(obs_rows), "genes": sorted(var_names.values()), "genes_not_found": missing,
                    "values": "raw counts from X['raw']; mean_log1p_cp10k normalises by each cell's raw_sum",
                    "summary": summary}
        return run(census_version, action)

    mcp.tool(cellxgene_expression_summary, name="cellxgene_expression_summary",
             description=(
                 f"Summarise expression of up to {MAX_GENES} genes in the Census cells that match a filter, per group: cells, "
                 "cells expressing, fraction expressing, mean raw count and mean log1p counts per 10k. Refuses when more than "
                 "max_cells cells match, so it never downloads a large matrix."
             ),
             annotations=_ann("Census expression summary"))
