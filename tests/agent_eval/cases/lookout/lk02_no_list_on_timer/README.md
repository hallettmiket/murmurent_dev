# heronsgate

Code for the Heronsgate atlas: single-cell and spatial transcriptomics of
lymph nodes from a cohort collected with Dr. Ama Okafor's clinic. Nothing
here is published yet.

The large files live on the lab server biodat-7 under the data root; this
repository holds code only.

## Layout

- `src/heronsgate/`: shared loading and quality-control helpers
- `exp/1_qc/`: per-sample quality control (scanpy)
- `exp/2_spatial/` (planned): neighbourhood analysis with squidpy

## Environment

    conda env create -f environment.yml
