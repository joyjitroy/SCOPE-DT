# Legacy evaluation code

This folder holds the earlier experiment package. It produces the results reported in
Sections 5.3 to 5.6 of the paper:

| Paper item | Section | Data file |
|---|---|---|
| Table 6, permit enforcement | 5.3 | `permit_tests.csv` |
| Figure 3, recovery correctness and delay | 5.4 | `recovery_tests.csv` |
| Figure 4, mechanism sensitivity | 5.5 | `ablation.csv` |
| Figure 5, scalability and estimated cost | 5.6 | `scaling_benchmark.csv` |

Containment results (Section 5.2, Table 5, Figure 2) are **not** taken from this folder.
They come from the label-free reimplementation in `../src`.

`metadata.json` lists the model assumptions and limitations of this package. Recovery
times, sensitivity estimates and processing costs here are generated from configured
models, as stated in the paper. The original package notes are kept in
`README_original.md`.

The package uses the Python 3 standard library only. Entry points are `simulate.py`
and `run.py` (with `model.py` and `workload.py`).
