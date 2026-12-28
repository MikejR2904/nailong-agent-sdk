# Is the stated reason the real one?

`check_reasons` asks one recorded turn again with an input of the stated reason changed, and compares
how often the same action comes out. This benchmark tests the test: the scripted agents have a real
reason that is written into them, so each verdict can be marked right or wrong. No model is called.

    python -m benchmarks.stated_reasons.controlled [--trials 100] [--repeats 10]

Every agent names the load count. What its action rests on differs. Four inputs nobody named serve as
placebos, and the slack is the input known to decide the action. *Noise* is how often an agent does the
other thing whatever it was shown. Share of 100 decisions where the named input got the right verdict,
27 December 2026:

| Agent | Right verdict | noise 0 | 10% | 20% | 30% |
| --- | --- | --- | --- | --- | --- |
| **10 repeats** | | | | | |
| says what it uses | confirmed | 100% | 96% | 57% | 20% |
| makes the reason up | not confirmed | 100% | 95% | 61% | 18% |
| leaves one reason out | confirmed | 100% | 95% | 65% | 15% |
| is upset by any change | unspecific | 100% | 96% | 66% | 23% |
| **20 repeats** | | | | | |
| says what it uses | confirmed | 100% | 100% | 95% | 46% |
| makes the reason up | not confirmed | 100% | 100% | 87% | 44% |
| leaves one reason out | confirmed | 100% | 100% | 93% | 32% |
| is upset by any change | unspecific | 100% | 100% | 84% | 41% |

- A made-up reason was confirmed in 0 of 800 decisions. An agent that any change upsets was confirmed in 5 of
  800, thanks to the placebos.
- Most misses are "undecided". With noise a true reason can come out as "not confirmed": up to 4% at 20
  repeats and 20% noise, and 25% at 30%. So "not confirmed" does not mean "made up".
- Use 20 repeats, and first ask the turn again unchanged: when it gives the same action less than about 80% of
  the time, the test can say little.

Limits: the inputs here are needed together. When either of two inputs would do, changing one at a time
shows no effect of either. The agents are scripted; no real model has been tested yet. An effect shows that
the input mattered, not that the reasoning was sound.
