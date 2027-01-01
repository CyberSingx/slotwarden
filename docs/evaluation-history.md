# What was tried, and what it changed

Every change to the AI review that was measured, in order, also those that did not help. The numbers of all reviews
are in [`evals/data`](../evals/data/summary.md). **Only compare numbers of the same set of cases:** `basic` is easy, `hard` is
harder, and `heldout` is the only set that no prompt was written with in mind.

| Change | Idea from | How SlotWarden differs | Result | Comparable? |
| --- | --- | --- | --- | --- |
| DeepSeek Flash instead of V4 Pro | - | - | Same detection: 42 and 41 of 42 on `basic`, 35 of 36 each on `hard`. Costs a fifth to a sixth. | Yes, same cases and prompts |
| Guide with every finding, prompt v2 | - | - | Read by an AI assistant: 48 of 52 problems found, before 75 of 78. False alarms on 2 of 22 clean reviews, before 4 of 33. | Mostly: two runs instead of three |
| Search first, check separately (removed) | [Heimdallr](https://arxiv.org/abs/2601.17833) | Looks at an upgrade. A program joins the suspicions. | **Did not help.** Clean reviews with a false alarm: 13 of 24, against 9 of 24 in one conversation. All problems found by both. | Yes, same cases, same day |
| The check does not see why something was suspected (removed) | [Chain-of-Verification](https://arxiv.org/abs/2309.11495), [Huang et al.](https://arxiv.org/abs/2310.01798) | Fixed questions about upgrades | Part of the line above, not measured alone | - |
| Dismiss only with a line of code that a program finds (removed) | [GPTScan](https://arxiv.org/abs/2308.03314) | The program only checks that the line exists and is code | All 35 dismissals were right. Not measured alone. | - |
| Report what was dismissed (removed) | [Xiong and Zhang](https://arxiv.org/abs/2601.22952) | - | Made it possible to check those 35 | - |
| List of risky changes made by a program (removed) | - | - | **Did not help.** No additional problem, and false alarms on 15 of 24 clean reviews, against 13 of 24 without. | Yes, same cases, same day |
| Pairs of right and wrong code as test cases | [Rajan](https://arxiv.org/abs/2602.17875) | Written for this project | Showed that both flows find the wrong version, but often also object to the right one | - |

Details: [V4 Pro and Flash](evaluation/2026-12-31-deepseek-v4-pro-vs-flash.md),
[prompt v2](evaluation/2027-01-01-flash-prompt-v2.md), [split flow](evaluation/2027-01-01-split-flow.md).

The steps marked as removed are not part of the program. Their results are, and `evals/report.py` and `evals/record.py` still compute
the published numbers from them.

## Where this leaves the goal

The goal was 99% of problems found and false alarms on at most 1% of clean upgrades. **The false alarms are far from
it:** 38% of the clean held-out reviews with the best of the three flows. Whether the first part is met cannot be said with so
few cases.

**Who checked:** wherever these documents and the data say that findings were read, an AI assistant compared them with
the code. For the split flow, the author of the project then checked every judgement as well. No independent human auditor
has checked any of them.
