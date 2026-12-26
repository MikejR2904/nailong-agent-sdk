# Research-driven optimizations: what the papers add to the textbook flow, and how to use it

Textbooks give the stable foundation (see [[reference/bibliography]]). Papers add methods that tools
and open flows now use, and claims that are still contested. For each item: what the method is, what
it is good for, where it shows up in a flow, and how well supported it is. The evidence level of
each source is in the bibliography; treat `excerpt` sources as leads to confirm.

## Placement: analytic, electrostatic, GPU

- Idea: model cells as charges and placement density as an electric field. The density penalty comes
  from solving Poisson's equation with FFT-based methods, and the optimizer is Nesterov's method, which
  the ePlace work reports converges faster than the conjugate-gradient solvers used before
  [S:lu2015eplace].
- RePlAce improves on it with constraint-oriented local smoothing (a density function that sees
  local overflow of area resources, per bin) and dynamic step-size adaptation; the authors report
  about 2 percent average wirelength (HPWL) reduction over the best known ISPD-2005 and ISPD-2006
  results and 2.73 percent on MMS benchmarks, and a routability extension with 8.5 to 9.6 percent scaled
  HPWL reduction on DAC-2012 and ICCAD-2012 suites, all from one placement engine [S:cheng2019replace].
- OpenROAD uses RePlAce for mixed-size placement of macros and cells, and the flow is built toward a
  no-human, 24-hour RTL-to-layout target [S:ajayi2019openroad].
- DREAMPlace casts analytical placement as training a neural network and runs the wirelength and
  density kernels on a GPU; its authors report about 40 times speed-up over a multi-threaded RePlAce
  with no quality loss (abstract-level evidence only) [S:dreamplace2019].
- Use: it explains what a commercial or open placer's knobs do. Density target and cell inflation
  shape the electrostatic field; timing- and congestion-driven modes re-weight nets or inflate
  cells; more iterations buy wirelength at runtime cost. Compare placers on the same benchmark
  with the same metric: HPWL, routed wirelength, congestion and timing can rank them differently
  ([[physical/placement]]).

## Macro placement with reinforcement learning: contested

- A 2021 Nature paper from Google reported that reinforcement learning produced macro placements
  superior or comparable to human experts in hours [S:cheng2023macro]. A 2023 ISPD assessment by a UC San Diego group,
  reimplementing the missing pieces openly, reported that the open Circuit Training implementation
  uses placement information from its input (reducing routed wirelength by 7 to 10 percent), and that
  simulated annealing, the commercial concurrent macro placer, RePlAce and an
  NVIDIA DREAMPlace-based macro placer (AutoDMP) are competitive or better on several modern
  benchmarks, and far faster on the one design with published times (0.05 to 0.3 hours for the
  commercial placer, RePlAce and AutoDMP, against 32 hours of Circuit Training and a 12.5-hour
  cap for annealing) [S:cheng2023macro].
- Status: the two sides disagree about baselines and benchmarks, and the assessment has been revised.
  Do not adopt either claim as settled. If you need macro placement, run the commercial or open
  placer first, add a learned or annealing method only as a measured comparison on your own
  benchmark, and judge by routed wirelength, congestion and post-route timing, not proxy cost alone.

## Logic synthesis: AIGs, rewriting, scripts, SAT

- ABC represents logic as And-Inverter Graphs with structural hashing, then applies local
  transformations (rewriting, refactoring, balancing, resubstitution), maps to a library, and
  includes sequential synthesis, retiming, SAT sweeping and formal verification in the same system
  [S:brayton2010abc]. Yosys uses ABC for mapping, so the open flow inherits it ([[reference/open-source-flow]]).
- Use: result quality depends on the script (the order of rewriting, balancing and mapping
  passes). Commercial tools hide the script; with ABC, try the standard scripts first and change one
  pass at a time. Re-verify equivalence after any script change ([[synthesis/netlist-verification]]).

## Retiming and cycle structure

- Retiming moves registers across combinational logic to shorten the clock period or reduce register
  count while preserving behaviour; it can never change the number of registers on a cycle
  [S:leiserson1991].
- Use: it is why a feedback loop cannot be pipelined by retiming alone, and why a loop that limits the
  clock needs an architectural change (look-ahead, c-slowing). It is also why equivalence checking
  after retiming needs the tool's mapping information ([[synopsys/formality-guide]]).

## Clock skew as a resource

- Choosing each register's clock arrival deliberately, instead of minimizing skew, can let the
  clock period fall below the worst combinational path between zero-skew neighbours; the idea is
  credited to Fishburn's 1990 formulation as a constraint-solving problem (abstract-level evidence)
  [S:fishburn1990]. Tools implement it as useful skew in concurrent clock and data optimization
  ([[physical/clock-tree-synthesis]]).
- Use: spend it on setup-critical paths whose neighbours have slack, and re-check hold.

## Formal: property directed reachability

- PDR (IC3) proves safety properties by building clauses that are inductive relative to stepwise
  approximations of the reachable states, without unrolling the transition relation as bounded
  model checking does [S:bradley2011]; ABC includes it among its verification engines
  [S:brayton2010abc].
- Use: when a formal tool reports proofs under different engine names, "PDR" or "IC3" is the engine
  that gives unbounded proofs on control logic; bounded engines find shallow bugs quickly
  ([[verification/formal-verification]]).

## Datapath

Kogge-Stone, Sklansky and Brent-Kung adders, carry-save trees and prescaled counters are
textbook structures that tools select by constraint ([[rtl/arithmetic-architectures]]).

## Freedom to change the schedule

Equivalence checking fixes the cycle-by-cycle behaviour, so it also forbids a better schedule or
memory order. A 2026 study lets an agent change both and checks only that the output data of a task
are right for its inputs, on six benchmarks from matrix products to a RISC-V ALU
[S:arnold2026beyond].

- Use: decide first which contract holds. Same cycles: prove it with equivalence checking. Same
  results only: equivalence checking will fail by design, and you need a strong task-level check
  with stalls, back-to-back tasks and extreme values ([[verification/proving-checks-can-fail]]).
- Record latency and throughput with the area: the baseline and the new design no longer take the same
  number of cycles.

## How to evaluate a new optimization claim

1. Find the benchmark and metric: HPWL, routed wirelength, timing (WNS and TNS after routing),
   congestion, power, runtime. A gain in one proxy often does not carry to the others.
2. Check the baseline: same tool version, same constraints, same seeds, and a competitive baseline
   rather than a weak one.
3. Check reproducibility: open code and data, or enough detail to reimplement.
4. Check the technology: results on academic benchmarks or open enablements may not transfer to
   an advanced-node commercial flow.
5. Try it on your own design as a controlled experiment: one change, repeated seeds, the same report
   set ([[flow/agent-playbook]]).

## Related pages

[[reference/bibliography]], [[reference/verification-log]], [[synthesis/optimization-playbook]],
[[physical/timing-closure]].
