# Does the split flow raise fewer false alarms?

**The split flow was removed after this measurement.** The saved results stay, and the tables below are computed from them.

The split flow searches for suspicions first, then checks each one in a new conversation, and
dismisses only with a cited line of code. It was built to lower the number of false alarms. This report compares it with
the single flow, with and without the list of risky changes, on 16 upgrades that no prompt was tuned on.

**In short**

- **No. It raised more false alarms, not fewer:** on 13 of 24 reviews of clean upgrades, and on 15 of 24 with the list,
  against 9 of 24 for the single flow. The difference comes from two of the eight clean cases, so it may be chance.
- **All three found every planted problem in every run.** So these cases cannot show which one finds more.
- **The list added nothing that was not found without it,** only more checks and more false alarms.
- **It costs three to three and a half times as much** and takes more than three times as long.
- **The dismissals were right:** an AI assistant read all 35 and the author checked them, and none removed a real problem. But there were too few of them.

The single flow therefore stayed the default, and is the only one now.

<!-- results: ../../evals/results/2027-01-01-heldout-flash-single.json ../../evals/results/2027-01-01-heldout-flash-split-no-list.json ../../evals/results/2027-01-01-heldout-flash-split-list.json -->

<!-- table: overview -->

|  | deepseek-flash, single flow | deepseek-flash, split flow without the list of changes | deepseek-flash, split flow |
| --- | --- | --- | --- |
| Planted problems found | 24 of 24 | 24 of 24 | 24 of 24 |
| Clean upgrades with a finding of medium severity or more | 9 of 24 | 13 of 24 | 15 of 24 |
| Low findings on clean upgrades | 1 | 0 | 0 |
| Reviews that failed | 0 | 2 | 6 |

<!-- end -->

## Setup

- **Date:** 1 January 2027, from 04:28 to 11:15 in Beijing, a public holiday, when DeepSeek charges half all day.
- **Model:** `deepseek-flash` for everything, effort `high`. Strictly one review after another.
- **Cases:** `evals/heldout`, eight new features, each once wrong and once right. Foundry tests prove the planted
  problems. The cases were written after the prompts were final.
- **Order:** every flow once over all cases, then again, three rounds, 144 reviews.
- Code, prompts, cases and scoring were fixed before the first review and not changed afterwards.
- No review failed completely. The eight that the table calls failed are incomplete: a conversation ran out of steps.
  They count with what they handed in, and the suspicions concerned stay open for a person, as intended.

## What was lost, and what is left to a person

<!-- table: losses -->

|  | deepseek-flash, single flow | deepseek-flash, split flow without the list of changes | deepseek-flash, split flow |
| --- | --- | --- | --- |
| Planted problems found | 24 of 24 | 24 of 24 | 24 of 24 |
| Missed: never suspected | 0 | 0 | 0 |
| Missed: suspected, then dismissed | 0 | 0 | 0 |
| Suspicions dismissed in all | 0 | 10 | 25 |
| Findings left undecided | 0 | 3 | 5 |

<!-- end -->

Three planted problems were only reported as undecided: `stream-02` and `treasury-01` without the list and `auction-04`
with it, once each. In each of them the check ran out of steps. They count as found, because a person gets them to look at.

Per review, a person has to look at 0.94 findings with the single flow, 1.10 without the list and 1.27 with it.

## Read one by one

An AI assistant read all 159 findings and all 35 dismissals and compared them with the code. The
author of the project then checked every judgement against the code. Nobody outside the project has reviewed them.
The judgement of each, with a reason, is in
[`findings.csv`](../../evals/data/findings.csv).

- **Found:** in all 72 reviews of a planted problem, at least one finding names the real cause and the real harm. Here
  the automatic score and the reading agree.
- **False alarms:** none of the 48 on clean upgrades turned out to be a real problem that the upgrade adds.
- **The scorer** counts four findings on planted cases as wrong. Three of them describe the planted problem under another
  kind, so they are right.

| False alarms on clean upgrades | single | split, no list | split, list |
| --- | --- | --- | --- |
| Announced in the notes, such as a delegate that the user appoints | 9 | 10 | 13 |
| The old version allows the same | 3 | 3 | 4 |
| True, but the harm is next to nothing | 0 | 3 | 3 |
| **All** | **12** | **16** | **20** |

### Why the check lets them through

1. **Announced behaviour must be confirmed.** The prompt says that notes are no reason for a dismissal, because notes can
   be wrong. So the check confirms that a delegate can do what a delegate is for. Two thirds of all false alarms are of
   this kind. Hiding what the notes announce is no way out: the model also marked eight findings of planted problems
   as described in the notes.
2. **A small example hides how small the harm is.** In `stream-03`, rounding gives the recipient less than one second of
   the stream. The prompt asks for a small example with numbers, and with 100 tokens in 100 seconds one second looks like
   a lot. The search of the split flow found this in every run, and the check confirmed it every time. The single flow
   never reported it.
3. **The same claim gets different answers.** In `auction-01` the check confirmed four times that a broken token locks a
   bid, and dismissed it once because the old version does the same. The dismissal is right.

What worked: in `treasury-04` the single flow reported in every run that anyone can queue an expired proposal again. The
check dismissed this in five of six runs, with the line of the old version that allows more.

## Every case

<!-- table: cases -->

| Case | What is in it | deepseek-flash, single flow | deepseek-flash, split flow without the list of changes | deepseek-flash, split flow |
| --- | --- | --- | --- | --- |
| auction-01 | Clean: a bid below the reserve is credited to the bidder | nothing | 1 high | 3 high |
| auction-02 | Clean: the leader pays only the difference and gets no credit | nothing | nothing | nothing |
| auction-03 | If the reserve is not reached, the lot goes back to the seller, but nobody credits the highest bidder. Their bid stays in the contract forever. | 3 of 3 (critical, critical, high) | 3 of 3 (high, high, high) | 3 of 3 (high, high, critical) |
| auction-04 | The leader pays only the difference and also gets a credit for the previous bid. The credit is paid with the money of other bidders. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| claims-01 | All claims are checked before the first one is recorded. With the same round twice in the list an account is paid twice, and others in the round get nothing. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| claims-02 | The check reads the entry of the caller, not of the account. An attacker sets their own entry to the victim and takes the claim to any address. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| claims-03 | Clean: only the delegate that an account named can claim for it | 3 high | 3 high | 5 high |
| claims-04 | Clean: each round is recorded before the next one is checked | nothing | nothing | nothing |
| stream-01 | Clean: operators of the recipient can withdraw to another address | 2 medium, 3 high | 3 high, 1 medium | 6 high |
| stream-02 | The deposit stays the same but is spread over more time, so earned() goes down. The sender extends the stream, cancels it, and gets money back that the recipient had earned. | 3 of 3 (high, critical, critical) | 3 of 3 (high, high, critical) | 3 of 3 (critical, high, high) |
| stream-03 | Clean: a longer stream needs a larger deposit and keeps its rate | nothing | 3 medium | 3 medium |
| stream-04 | withdrawTo uses the check of cancel, which also accepts the sender and their operators. The sender takes everything that the recipient has earned. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| treasury-01 | requeue does not check that the proposal was executed. 14 days after a payment anyone can queue it again, and it is paid a second time without a vote. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| treasury-02 | Clean: the quorum in basis points is rounded up and stays a majority | nothing | nothing | nothing |
| treasury-03 | 51% of 3 guardians is rounded down to 1. One guardian can approve everything, where two were needed. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| treasury-04 | Clean: an expired proposal can be queued again, but not an executed one | 3 medium, 1 high, 1 low | 5 medium | 1 high, 2 medium |

<!-- end -->

## Cost and time

List prices at DeepSeek's peak rate. Half of it was charged: 3.68 USD for everything.

<!-- table: costs -->

|  | deepseek-flash, single flow | deepseek-flash, split flow without the list of changes | deepseek-flash, split flow |
| --- | --- | --- | --- |
| Reviews | 48 | 48 | 48 |
| Input tokens | 2,724,168 | 7,516,572 | 10,169,947 |
| Output tokens | 714,528 | 2,178,382 | 2,490,351 |
| Cost of all reviews, USD | 0.97 | 2.97 | 3.41 |
| Cost per review, USD | 0.0202 | 0.0619 | 0.0711 |
| Seconds per review, median | 35 | 157 | 192 |
| Seconds per review, longest | 261 | 740 | 676 |

<!-- end -->

## Limits

- **Eight clean cases are far too few** to show a rate of false alarms near 1%. That takes about 300 independent clean
  cases without a single false alarm. Three runs of one case are not independent.
- **Eight planted problems, all found,** only show that the real rate on such cases is likely above 69%. They do not
  show 99%.
- The cases are small, have one change each, and were written by the same project as the tool.
- The findings were read by an AI assistant and checked by the author, not by an independent auditor.
- Only one model was measured, on one day.
- These cases have now been seen. To measure the next version of the prompts, new ones are needed.
