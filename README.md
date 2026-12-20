# SCOPE-DT

**Scoped Containment and Obligation-guided Permit Enforcement for Digital Twins**

Code, data, figures and tables for the paper *SCOPE-DT: Dependency-Aware Authority
Containment and Recovery for Agentic Digital Twins*.

SCOPE-DT restricts only the agent actions whose dependency requirements an incident
breaks. It combines three mechanisms:

- **Dependency-aware containment** over AND, OR and quorum requirements
- **Execution permits bound to dependency epochs**, so only relevant changes invalidate a permit
- **Incident-specific recovery obligations** that gate the return of normal authority

![SCOPE-DT architecture](figures/F1_Trusted_Control_Enforcement_Boundary.png)

## Repository layout

```
src/        Label-free containment evaluation (Section 5.2)
  containment.py   Generates 288 paired runs and all method decisions
  analyze.py       Domain CIs, paired differences and Figure 2 data
  results/         Output of the two scripts above
scripts/    Figure generation
  plot_figure2.py  Draws Figure 2 from src/results
legacy/     Earlier evaluation package (Sections 5.3 to 5.6)
figures/    Paper figures (PNG) and the architecture source (draw.io)
tables/     LaTeX tables generated from the results
```

## Reproducing the results

Requires Python 3.10 or later. The containment code uses the standard library only.
Figure scripts need `matplotlib` and `numpy`.

```
cd src
python containment.py
python analyze.py
cd ..
python scripts/plot_figure2.py
```

The generator seed is fixed (20261011), so reruns give identical output.

## Paper-to-file map

| Paper item | Source | Output |
|---|---|---|
| Table 4, configuration | `src/containment.py` | `tables/T4_experimental_setup.tex` |
| Table 5, containment by domain | `src/analyze.py` | `src/results/table5_domain_ci.csv`, `tables/T5_containment_results.tex` |
| Section 5.2, paired differences vs. directed reachability | `src/analyze.py` | `src/results/paired_directed_reachability.csv` |
| Section 5.2, optional conservative gate | `src/containment.py` | `src/results/summary.json` |
| Figure 2, scenario heatmaps | `scripts/plot_figure2.py` | `figures/F2_Incident_Scenarios.png` |
| Section 5.6, predicate evaluation counts | `src/containment.py` | `src/results/summary.json` |
| Table 6, Figures 3 to 5 | `legacy/` | see `legacy/README.md` |

## Evaluation notes

- All workloads are generated. No production system or real deployment data is used.
- In `src/`, every method decides from the same observed dependency status. Ground-truth
  safety labels are computed after all decisions and used only for scoring.
- SCOPE-DT and full policy reevaluation evaluate the same predicates on the same inputs,
  so their decisions match. SCOPE-DT recomputes only affected actions (6,901 predicate
  evaluations versus 75,037).
- `label_assisted_reference` in `summary.json` is an optimistic reference that reads the
  safety labels. It is reported for comparison only and is not a deployable method.
- Recovery times, sensitivity estimates and processing costs in `legacy/` come from
  configured models, as stated in the paper.

## Citation

See `CITATION.cff`.

## License

MIT. See `LICENSE`.
