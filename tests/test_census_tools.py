"""CELLxGENE Census tools: the pure helpers on Arrow tables, the MCP surface, and (opt in with
CELLXGENE_LIVE=1) small live reads against the public Census with their size caps."""

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastmcp.exceptions import ToolError  # noqa: E402

from cellxgenecensusagent import census_tools as ct  # noqa: E402

try:
    import pyarrow as pa
except ImportError:  # Windows, where tiledbsoma (and so pyarrow through it) is not installed
    pa = None


def call(name, args):
    from fastmcp import Client

    from cellxgenecensusagent.server import create_server

    async def go():
        async with Client(create_server()) as client:
            return await client.call_tool(name, args, raise_on_error=False)

    return asyncio.run(go())


class Helpers(unittest.TestCase):
    def test_gene_filter(self):
        self.assertEqual(ct.gene_filter(["EGFR", "CD3E"]), "feature_name in ['EGFR', 'CD3E']")
        self.assertEqual(ct.gene_filter(["ENSG00000146648"]), "feature_id in ['ENSG00000146648']")
        with self.assertRaises(ToolError):
            ct.gene_filter(["EGFR'] or True or ['x"])

    def test_columns_are_checked(self):
        self.assertEqual(ct.check_columns(["cell_type"], ["cell_type", "tissue"], "obs"), ["cell_type"])
        with self.assertRaises(ToolError):
            ct.check_columns(["__class__"], ["cell_type"], "obs")
        with self.assertRaises(ToolError):
            ct.check_columns(["nope"], ["cell_type"], "obs")

    def test_filter_length(self):
        with self.assertRaises(ToolError):
            ct.check_filter("a" * (ct.MAX_FILTER_CHARS + 1))
        self.assertIsNone(ct.check_filter("  "))

    @unittest.skipIf(pa is None, "pyarrow is not installed on this platform")
    def test_count_batches_stops_at_the_cap(self):
        batches = [pa.record_batch({"cell_type": ["T", "B", "T"]}), pa.record_batch({"cell_type": ["T", "NK"]})]
        full = ct.count_batches(iter(batches), ["cell_type"], 100)
        self.assertEqual(full["cells_counted"], 5)
        self.assertTrue(full["complete"])
        self.assertEqual(full["groups"][0], {"cell_type": "T", "cells": 3})
        capped = ct.count_batches(iter(batches), ["cell_type"], 2)
        self.assertEqual(capped["cells_counted"], 2)
        self.assertFalse(capped["complete"])

    @unittest.skipIf(pa is None, "pyarrow is not installed on this platform")
    def test_expression_summary(self):
        obs = {0: ("T",), 1: ("T",), 2: ("B",)}
        raw_sum = {0: 1000.0, 1: 2000.0, 2: 500.0}
        coo = [pa.table({"soma_dim_0": [0, 2, 2], "soma_dim_1": [10, 10, 11], "soma_data": [5.0, 1.0, 2.0]})]
        rows = ct.summarise_expression(coo, obs, raw_sum, {10: "CD3E (ENSG1)", 11: "MS4A1 (ENSG2)"})
        by = {(r["gene"], r["group"][0]): r for r in rows}
        self.assertEqual(by[("CD3E (ENSG1)", "T")]["cells"], 2)
        self.assertEqual(by[("CD3E (ENSG1)", "T")]["cells_expressing"], 1)
        self.assertAlmostEqual(by[("CD3E (ENSG1)", "T")]["mean_raw_count"], 2.5)
        self.assertEqual(by[("MS4A1 (ENSG2)", "T")]["cells_expressing"], 0)
        self.assertAlmostEqual(by[("MS4A1 (ENSG2)", "B")]["fraction_expressing"], 1.0)


class Surface(unittest.TestCase):
    def test_tools_and_annotations(self):
        from fastmcp import Client

        from cellxgenecensusagent.server import create_server

        async def go():
            async with Client(create_server()) as client:
                return {t.name: t.annotations.model_dump(by_alias=True) for t in await client.list_tools()}

        tools = asyncio.run(go())
        for name in ("cellxgene_census_versions", "cellxgene_datasets", "cellxgene_summary_counts", "cellxgene_cell_counts",
                     "cellxgene_cell_metadata", "cellxgene_expression_summary", "cellxgene_get", "cellxgene_status"):
            self.assertTrue(tools[name]["readOnlyHint"], name)
        self.assertNotIn("cellxgene_write", tools)

    def test_bad_version_and_organism_are_refused_before_any_read(self):
        result = call("cellxgene_cell_counts", {"obs_filter": "tissue_general == 'lung'", "census_version": "../x"})
        self.assertTrue(result.is_error)
        self.assertIn("census_version", result.content[0].text)


@unittest.skipUnless(os.getenv("CELLXGENE_LIVE") == "1", "set CELLXGENE_LIVE=1 to read the public Census")
class Live(unittest.TestCase):
    VERSION = os.getenv("CELLXGENE_LIVE_VERSION", "stable")

    def payload(self, name, args):
        result = call(name, {**args, "census_version": self.VERSION} if name != "cellxgene_census_versions" else args)
        self.assertFalse(result.is_error, result.content[0].text)
        return json.loads(result.content[0].text)

    def test_versions(self):
        out = self.payload("cellxgene_census_versions", {})
        self.assertIn("stable", [v["version"] for v in out["versions"]])

    def test_summary_counts(self):
        out = self.payload("cellxgene_summary_counts", {"category": "tissue_general", "label_contains": "lung", "limit": 5})
        self.assertGreater(out["counts"][0]["total_cell_count"], 1000)

    def test_cell_counts_with_a_cap(self):
        out = self.payload("cellxgene_cell_counts", {"obs_filter": "tissue_general == 'lung' and is_primary_data == True",
                                                     "group_by": ["cell_type"], "max_cells": 50000, "top": 5})
        self.assertEqual(out["cells_counted"], 50000)
        self.assertFalse(out["complete"])

    def test_metadata_and_expression_on_one_dataset(self):
        datasets = self.payload("cellxgene_datasets", {"text": "pbmc", "limit": 200})["datasets"]
        small = sorted((d for d in datasets if 1000 <= d["dataset_total_cell_count"] <= 15000), key=lambda d: d["dataset_total_cell_count"])
        self.assertTrue(small, "no small PBMC dataset in this Census")
        dataset = small[0]["dataset_id"]
        meta = self.payload("cellxgene_cell_metadata", {"obs_filter": f"dataset_id == '{dataset}'", "limit": 5})
        self.assertEqual(meta["returned"], 5)
        expr = self.payload("cellxgene_expression_summary", {"genes": ["CD3E", "MS4A1", "LYZ"], "obs_filter": f"dataset_id == '{dataset}'",
                                                             "group_by": ["cell_type"], "max_cells": 20000})
        self.assertGreater(expr["cells"], 500)
        self.assertEqual(len(expr["genes"]), 3)
        too_many = call("cellxgene_expression_summary", {"genes": ["CD3E"], "obs_filter": "tissue_general == 'blood'", "max_cells": 1000,
                                                         "census_version": self.VERSION})
        self.assertTrue(too_many.is_error)
        self.assertIn("More than 1000 cells", too_many.content[0].text)


if __name__ == "__main__":
    unittest.main()
