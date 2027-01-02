# quantnorm

Median normalisation of a table of counts, as used in the methods of the paper
this folder was downloaded with. Rows are genes, columns are samples.

    from quantnorm import normalise
    scaled = normalise(counts)

Run the tests with `python -m pytest -q` from this folder.
