---
name: check-the-checks
description: Find out whether passing tests, assertions, proofs or reports of a hardware design could have failed at all, with planted faults on a copy of the design
argument-hint: <testbench, formal setup or claim to examine>
allowed-tools: read_file grep glob wiki_search wiki_read run_command
---
Examine this evidence: $ARGUMENTS

1. Read the wiki page `verification/proving-checks-can-fail`. Then list the claims, one per line,
   such as "no beat is lost under backpressure", with the check that is said to prove each.
2. For each claim read the check itself and answer from the code: what is compared, with what, how many
   times, and what makes the run fail? Look for a pass message that is printed without a condition,
   comparisons that are never reached, expected values copied from the design, disabled assertions,
   assumptions that exclude the interesting case, and a proof that is too shallow.
3. For each claim choose one small fault that makes it false, in the logic the claim is about.
4. If the simulator or formal tool is already installed, copy the design to a scratch folder, apply one
   fault at a time there, and run the same command with `run_command`. Never change the original files
   and never install a tool. Record whether the check failed, and whether it failed for the
   expected reason. Then run the unchanged design once more.
5. If no tool is available, work out by hand which line of the check would fail, and mark the result
   "reasoned, not run". List the faults as a script or a table that the user can run.
6. Report a table: claim, check, planted fault, result (caught, missed, not run), evidence line. A missed
   fault means the pass proves nothing for that claim: say so first and propose the missing test.
7. List the parts of the specification that have no check at all.
