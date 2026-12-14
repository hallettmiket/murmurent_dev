"""Shared helpers for the Heronsgate atlas: load a sample, run basic QC."""

import scanpy as sc


def load_sample(path):
    """Read one 10x sample into an AnnData object."""
    return sc.read_10x_h5(path)


def basic_qc(adata, min_genes=200, max_pct_mt=20):
    """Filter cells by gene count and mitochondrial fraction."""
    adata.var["mt"] = adata.var_names.str.startswith("MT-")
    sc.pp.calculate_qc_metrics(adata, qc_vars=["mt"], inplace=True)
    adata = adata[adata.obs.n_genes_by_counts >= min_genes]
    return adata[adata.obs.pct_counts_mt <= max_pct_mt]
