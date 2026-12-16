# Xcelium errors and warnings: xmvlog, xmelab, xmsim codes (CUVMUR, CUVHNF, CUVWSI, UNSRFA)

Messages look like `xmvlog: *E,CODE (file,line|col): text` where the tool is `xmvlog` (parse),
`xmelab` (elaboration) or `xmsim` (runtime) and the severity is N, W, E or F. The CODE (mnemonic) is
what you search and what `xmhelp` takes: `xmhelp xmelab CUVHNF` [V]. Confidence tags: `[V]`
confirmed in a public source, `[R]` recalled.

## Debug procedure

1. Find the first `*E` or `*F` in `xrun.log`; the severity line before the summary only counts.
2. Look up the mnemonic: `xmhelp <tool> <CODE>`.
3. Open the file at the given line and column; read two lines before.
4. Fix, then re-run with `-clean` if the library state may be stale.

## Messages

| Code and tool | Tag | Meaning | Typical cause and fix |
|---|---|---|---|
| `*E,CUVMUR` (xmelab) | R | instance of a module/primitive that is not defined | module file missing from the list; spelling; library not mapped; add source/library |
| `*E,CUVHNF` (xmelab) | V | hierarchical name component lookup failed | a hierarchical reference or `force`/bind target path does not exist, often in a netlist with flattened or escaped names; check instance paths |
| `*W,CUVWSI` (xmelab) | V | input ports were not connected (message shows count) | unconnected instance inputs; real missing connections or deliberate; connect or tie off |
| `*E,UNSRFA` (xmvlog) | V | an actual argument cannot be connected to the formal reference argument for the stated reason | a task/function or port connection with a mismatched type/direction; fix the type or direction |
| `*E,ERRIPR` (xmvlog) | V | error within protected (encrypted) source code | encrypted IP read with the wrong key or option; contact the vendor, use the correct decryption flags |
| license errors | R | feature not available or server unreachable | environment problem; [[flow/agent-playbook]] |

Use the table as a starting set. The exact codes in your release are in the Xcelium message guides
and in `xmhelp`.

## Common situations

- Hang with no time advance: zero-delay loop or `forever` without delay; interrupt and use `where`.
- `*E,CUVHNF` after switching from RTL to netlist: names changed (escaped or flattened); regenerate
  the force/bind scripts for the netlist.
- Elaboration warnings that many instances have unconnected inputs after adding a port to a
  module: update all instantiations.
- A `*W` at the top of a long log can become an error in the next release; clean warnings per
  rule rather than muting.

## Related pages

[[cadence/xcelium-guide]], [[debug/simulation-debug]], [[synopsys/vcs-errors]], [[reference/symptom-index]].
