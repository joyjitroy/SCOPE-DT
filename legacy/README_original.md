# SCOPE-DT: Experiment Package

Requires Python 3 standard library only. Use the same Python version for exact reproducibility. Each tests the same set of action proposals across methods. The generator varies incident severity, topology size, fault class, graph omission/misclassification, action scope, OR/quorum support, latency tails and recovery obligations. Confidence intervals bootstrap at level (900 iterations).


## Baselines

Global suspension, fixed local isolation, directed reachability, full policy reevaluation and an SCOPE-DT typed evidence-aware decision rule. 

## Methodology notes

(1) Define denominators before plotting. Unsafe execution/proposal differs from unsafe escape/unsafe proposal. 
(2) Bootstrap incident/trial units, not correlated proposal rows. 
(3) Separate latent `ground_truth_safe` labels from imperfect policy observations. 
(4) Report over-containment alongside unsafe execution. 
(5) Be explicit that millisecond latency is an assumed cost function rather than a system benchmark. 