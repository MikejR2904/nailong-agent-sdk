# Bibliography: the books and papers behind the wiki, and how much of each was read

Books establish the foundations; papers advance them. A tag `[S:key]` on a fact points at an entry
here. An entry says how the source was checked: `full` means its text was read for this wiki,
`excerpt` means only an abstract or a search excerpt was read, `catalog` means only a table of
contents or publisher description was seen. A claim is only as strong as that level. The claim-by-
claim record is in [[reference/verification-log]].

## Papers read in full text

- `cummings2000`: Clifford E. Cummings, "Nonblocking Assignments in Verilog Synthesis, Coding Styles
  That Kill!", SNUG San Jose 2000 (revision 1.2 copy). Eight guidelines for blocking and nonblocking
  assignments. Level: full.
- `cummings2002fifo`: Clifford E. Cummings, "Simulation and Synthesis Techniques for Asynchronous FIFO
  Design", SNUG San Jose 2002 (revision 1.2 copy). Gray pointers, extra-bit full and empty logic,
  pessimistic flag removal, reset of the two domains. Level: full.
- `leiserson1991`: Charles E. Leiserson and James B. Saxe, "Retiming Synchronous Circuitry",
  Algorithmica 6:5-35, 1991. Retiming preserves function and the register count on every cycle;
  minimum-period and minimum-register retiming algorithms. Level: full.
- `brayton2010abc`: Robert Brayton and Alan Mishchenko, "ABC: An Academic Industrial-Strength
  Verification Tool", CAV 2010. And-Inverter Graphs, rewriting, SAT, sequential synthesis and
  verification in one system. Level: full.
- `cheng2019replace`: Chung-Kuan Cheng, Andrew B. Kahng, Ilgweon Kang and Lutong Wang, "RePlAce:
  Advancing Solution Quality and Routability Validation in Global Placement", IEEE TCAD
  38(9):1717-1730, 2019 (DOI 10.1109/TCAD.2018.2859220). Level: full.
- `lu2015eplace`: Jingwei Lu et al., "ePlace: Electrostatics-Based Placement Using Fast Fourier
  Transform and Nesterov's Method", ACM TODAES 20(2), article 17, 2015 (DOI 10.1145/2699873).
  Read through the author's UC San Diego dissertation "Analytic VLSI Placement using Electrostatic
  Analogy", whose chapter 3 is the ePlace work. Level: full for the dissertation text, which covers
  the journal paper's method.
- `ajayi2019openroad`: Tutu Ajayi et al., "OpenROAD: Toward a Self-Driving, Open-Source Digital
  Layout Implementation Tool Chain", GOMACTech 2019, pp. 1105-1110. Level: full.
- `cheng2023macro`: Chung-Kuan Cheng, Andrew B. Kahng, Sayak Kundu, Yucheng Wang and Zhiang Wang,
  "Assessment of Reinforcement Learning for Macro Placement", ISPD 2023 (arXiv 2302.11014; a later
  version is titled "An Updated Assessment..."). Read as the authors' short-paper presentation, not the
  full paper. Level: excerpt.

## Textbook material read

- `weste2010`: Neil Weste and David Harris, "CMOS VLSI Design: A Circuits and Systems Perspective",
  4th edition, Addison-Wesley, 2010. Chapter 11 (datapath subsystems: adders, multi-input addition,
  comparators, counters, shifters, Gray codes) was read in full from the author's posted PDF. Level:
  full for chapter 11; the rest of the book was not read here.
- `harris2004`: David Harris, "Introduction to CMOS VLSI Design, Lecture 11: Adders", Harvey Mudd
  College, 2004 slides. Level: full.
- `cornell4740`: Cornell ECE 4740 "Digital VLSI Design", lecture 22, tree adders, 2018 slides
  (comparison table of ripple, Sklansky, Brent-Kung, Kogge-Stone, carry increment). Level: full.

## Sources only partly read

- `cummings2002reset`: Clifford E. Cummings and Don Mills, "Synchronous Resets? Asynchronous Resets?
  I am so confused! How will I ever know which to use?", SNUG San Jose 2002. The paper's host moved
  behind a login; only search excerpts were read. Level: excerpt.
- `ginosar2011`: Ran Ginosar, "Metastability and Synchronizers: A Tutorial", IEEE Design & Test
  28(5):23-35, 2011 (DOI 10.1109/MDT.2011.113). The paper's host was unreachable; the form of the
  MTBF expression was checked against a lecture deck on metastability (Chaney and Zar, Blendics,
  2010) and the paper's abstract. Level: excerpt.
- `dreamplace2019`: Yibo Lin et al., "DREAMPlace: Deep Learning Toolkit-Enabled GPU Acceleration for
  Modern VLSI Placement", DAC 2019 (journal version IEEE TCAD 40(4):748-761, 2021). Abstract-level
  evidence from the publisher and project pages: placement cast as neural-network training, GPU
  kernels, about 40 times faster than multi-threaded RePlAce. Level: excerpt.
- `ginosar2014`: Ginosar and coauthors, a 2014 study of variability in multi-stage synchronizers that
  reports existing MTBF models overestimate the margin. Search excerpt only. Level: excerpt.
- `bradley2011`: Aaron R. Bradley, "SAT-Based Model Checking without Unrolling", VMCAI 2011 (the
  method now called property directed reachability, PDR, implemented as IC3). Abstract only. Level:
  excerpt.
- `fishburn1990`: John P. Fishburn, "Clock Skew Optimization", IEEE Transactions on Computers
  39(7):945-951, 1990. Bibliographic record and abstract only. Level: excerpt.
- `kahng2022`: Andrew B. Kahng, Jens Lienig, Igor L. Markov and Jin Hu, "VLSI Physical Design: From
  Graph Partitioning to Timing Closure", 2nd edition, Springer, 2022. Chapters: partitioning, chip
  planning, global and detailed placement, global routing, detailed routing, specialized routing,
  timing closure. Table of contents only. Level: catalog.
- `bhasker2009`: J. Bhasker and Rakesh Chadha, "Static Timing Analysis for Nanometer Designs: A
  Practical Approach", Springer, 2009. Chapters include STA concepts, delay calculation, crosstalk
  and noise, configuring the STA environment, timing verification. Table of contents only. Level:
  catalog.
- `bushnell2000`: Michael L. Bushnell and Vishwani D. Agrawal, "Essentials of Electronic Testing for
  Digital, Memory and Mixed-Signal VLSI Circuits", Springer, 2000. Scan design is chapter 14 of 19.
  Table of contents only. Level: catalog.

## Foundations recommended but not read for this wiki

These are the standard references for topics the wiki covers. Nothing in the wiki is attributed to
them; consult them directly: J. Rabaey, A. Chandrakasan and B. Nikolic, "Digital Integrated
Circuits: A Design Perspective" (2nd ed., 2003); G. De Micheli, "Synthesis and Optimization of Digital
Circuits" (1994); N. Sherwani, "Algorithms for VLSI Physical Design Automation" (3rd ed., 1999);
M. Keating and P. Bricaud, "Reuse Methodology Manual for System-on-a-Chip Designs" (3rd ed., 2002);
J. Bergeron, "Writing Testbenches using SystemVerilog" (2006); the IEEE 1800 SystemVerilog and IEEE
1800.2 UVM standards; and the vendors' own user guides for the installed tool versions.

## Related pages

[[reference/verification-log]], [[reference/research-optimizations]], [[start-here]].
