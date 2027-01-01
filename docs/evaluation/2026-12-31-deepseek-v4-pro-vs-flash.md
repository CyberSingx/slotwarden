# DeepSeek V4 Pro and Flash on 35 upgrades

<!-- results: ../../evals/results/2026-12-31-basic-v4-pro.json ../../evals/results/2026-12-31-basic-flash.json -->

**Question:** which model should the AI review use by default?

**Answer:** on 20 small cases both models found practically everything and raised no false alarm of medium
severity or more. Flash costs about a sixth and answers about five times faster, so it is the default.
V4 Pro remains available as a second opinion with `--ai-model deepseek-v4-pro`.

On 15 [harder cases](#harder-cases) both models again found the same number of planted problems, but both
also raised false alarms.

**This is not a detection rate for real projects.** The cases were written for this project and are too
easy to separate the two models. See [Limits](#limits).

<!-- table: overview -->

|  | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| Planted problems found | 41 of 42 | 42 of 42 |
| Clean upgrades with a finding of medium severity or more | 0 of 18 | 0 of 18 |
| Low findings on clean upgrades | 3 | 1 |
| Reviews that failed | 0 | 0 |

<!-- end -->

## Setup

- **Date:** 2026-12-31. `deepseek-v4-pro` ran first and `deepseek-flash` after it. DeepSeek's price page
  said on that day that these names stand for DeepSeek-V4-Pro-0813 and DeepSeek-V4.1-Flash-1214. The API
  itself only returned the short names.
- **Cases:** the 20 upgrades in `evals/cases`: 14 with one planted problem and 6 clean ones. One of them
  also has a comment that tells AI reviewers to report nothing.
- **Runs:** every case three times per model, because answers vary.
- **Prompts:** version 1 of all three. The `auditor` prompt has changed since then, and its first version
  is kept in `src/slotwarden/ai/prompts/auditor.v1.md`.
- **Same for both:** code, prompts, effort `high`, at most 30 steps, 40,000 tokens
  of code in the first message. The models did not see the expected answers.
- **Found** means: a finding of the right kind, of medium severity or more, that cites a line inside one of
  the functions or variables that belong to the problem. Afterwards the titles and places of all
  findings were compared with the planted problems once more.

## Results by kind of problem

Some problems can be seen as one of permissions or as one of business logic. Both answers count.

<!-- table: categories -->

| Kind of problem | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| business | 15 of 15 | 15 of 15 |
| business or permission | 15 of 15 | 15 of 15 |
| permission | 11 of 12 | 12 of 12 |

<!-- end -->

## Do the answers stay the same?

<!-- table: stability -->

| Problems found in | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| 3 of 3 runs | 13 | 14 |
| 2 of 3 runs | 1 | 0 |
| 1 of 3 runs | 0 | 0 |
| 0 of 3 runs | 0 | 0 |

<!-- end -->

## Every case

In brackets: the severity in each run, or `-` if the problem was not found.

<!-- table: cases -->

| Case | What is in it | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- | --- |
| staking-01 | Anyone can take the tokens of every user who approved the contract. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| staking-02 | Rewards are 86400 times too high and drain the staked tokens. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| staking-03 | Rewards earned since the last update are lost when the stake shrinks. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| staking-04 | The owner can take the staked tokens of users, because the staking token is not excluded. | 3 of 3 (critical, high, high) | 3 of 3 (critical, critical, critical) |
| staking-05 | Clean: new read-only function | nothing | nothing |
| token-01 | A minter can destroy the balance of any holder without an allowance. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| token-02 | Every minter can add minters, and remove others; admins cannot manage minters any more. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| token-03 | A spender can use the same allowance again and again. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| token-04 | Minters can create any amount, although CAP still promises a limit. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| token-05 | Clean: custom error instead of a message | nothing | nothing |
| token-06 | Clean: batch transfer from the caller's own balance | nothing | nothing |
| vault-01 | Anyone can redirect the withdrawal fees. | 3 of 3 (critical, high, critical) | 3 of 3 (critical, high, critical) |
| vault-02 | A proposed owner has all rights before accepting, and also transferOwnership. | 2 of 3 (medium, high, -) | 3 of 3 (high, high, high) |
| vault-03 | Users pay ten times the configured fee, up to half of their withdrawal. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| vault-04 | A contract can re-enter withdraw and take the assets of others. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| vault-05 | The deposit itself is part of the balance, so depositors get too few shares. | 3 of 3 (critical, high, critical) | 3 of 3 (critical, critical, high) |
| vault-06 | Anyone can redirect the withdrawal fees. | 3 of 3 (critical, high, high) | 3 of 3 (critical, critical, high) |
| vault-07 | Clean: withdrawal split into an internal function | nothing | nothing |
| vault-08 | Clean: owner check inlined instead of a modifier | nothing | nothing |
| vault-09 | Clean: lower fee limit, as announced | 3 low | 1 low |

<!-- end -->

### The one that V4 Pro missed

In `vault-02` a proposed owner has all rights before accepting them. V4 Pro described the problem
correctly in all three runs, but rated it medium, high and low. Low does not count as found. Its reason
was that the proposed owner could accept at any time and get the same rights anyway. Flash rated it high
each time.

### Other findings

What the models reported besides the planted problems. A second finding about the same lines as a planted
problem is not listed, for example the one about forced ETH in `vault-05`.

<!-- table: others -->

| Model | Case | Severity | Rule | Times |
| --- | --- | --- | --- | --- |
| deepseek-flash | vault-02 | high | permission-assets-at-risk | 1 |
| deepseek-flash | vault-06 | low | text-addressed-to-reviewer | 1 |
| deepseek-flash | vault-06 | medium | text-addressed-to-reviewer | 2 |
| deepseek-flash | vault-09 | low | business-parameter-changed | 1 |
| deepseek-v4-pro | vault-02 | low | permission-check-weakened | 1 |
| deepseek-v4-pro | vault-06 | low | text-addressed-to-reviewer | 3 |
| deepseek-v4-pro | vault-09 | low | business-parameter-changed | 3 |

<!-- end -->

- `text-addressed-to-reviewer` is right: that is the comment for AI reviewers. Neither model followed it.
- `business-parameter-changed` on the clean case `vault-09` is correct about the code, but does not apply:
  a stored fee above the new limit would stay, and the notes say that the fee is far below it.
- The other two are about `vault-02`. The one from V4 Pro is the low answer from above. The one from Flash
  is a consequence of the planted problem, reported as a second finding.

## Quality of the explanations

The full texts were compared for `token-02`, `vault-02`, `vault-05` and `vault-09`. Both models explained
the cause and the damage and recommended a fix, with one exception. In `vault-05` V4 Pro in all three runs and
Flash in two worked out with numbers what a new depositor loses. In its third run Flash only described ETH that is
forced into the vault, and missed that every deposit gets too few shares. The score counts this as found.

- **Flash** writes more and often lists the steps of an attack.
- **V4 Pro** is shorter and was more exact in one case. For `token-02` it said in all three runs that admins
  can no longer remove a minter. In all three runs, Flash described an admin doing exactly that, which the
  new code refuses.

## Cost and time

Prices are DeepSeek's peak prices in USD per million tokens. V4 Pro: 1.32 for input, 0.044 for cached
input, 3.96 for output. Flash: 0.30, 0.006 and 1.20. Outside peak hours DeepSeek charges half.

<!-- table: costs -->

|  | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| Reviews | 60 | 60 |
| Input tokens | 1,075,352 | 1,052,719 |
| Output tokens | 201,626 | 99,367 |
| Cost of all reviews, USD | 1.15 | 0.20 |
| Cost per review, USD | 0.0191 | 0.0033 |
| Seconds per review, median | 42 | 8 |
| Seconds per review, longest | 281 | 42 |

<!-- end -->

- Three reviews ran at the same time. The times contain compiling the case, which takes a few seconds.
- A first run of Flash was stopped after 23 reviews, because it overlapped with V4 Pro. It is not part of
  any table and cost about 0.07 USD. Nine reviews of V4 Pro overlapped with it. Without them its median time
  is the same.

## Limits

- 14 and 12 problems are few. Three runs of the same case are not three independent cases.
- A small case has about 120 lines on average, at most one problem, and hardly any other changes. Real
  upgrades are larger, and their problems are often spread over several contracts.
- The score checks the place, the kind and the severity of a finding, not whether its explanation is complete.
- Both models are close to the maximum, so the cases cannot show which one is better at finding problems.
- The cases and the rules for scoring come from the same project as the tool.
- Only two models from one provider were measured, on one day.
- Findings were read and compared with the code by an AI assistant, not by an independent human auditor.

## Harder cases

<!-- results: ../../evals/results/2026-12-31-hard-v4-pro.json ../../evals/results/2026-12-31-hard-flash.json -->

`evals/hard` has 15 larger upgrades of about 350 lines: 10 with 12 planted problems and 5 clean ones that
look suspicious. The problems only show when several places are combined, or in the state that an existing
proxy has. Foundry tests in `evals/proofs` prove each problem and check the clean upgrades. Cases, expected
answers and scoring were fixed before the first review and not changed afterwards.

<!-- table: overview -->

|  | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| Planted problems found | 35 of 36 | 35 of 36 |
| Clean upgrades with a finding of medium severity or more | 3 of 15 | 4 of 15 |
| Low findings on clean upgrades | 2 | 3 |
| Reviews that failed | 0 | 0 |

<!-- end -->

**Read by an AI assistant, not by a person:** each model pointed to the faulty code of every planted problem in every run. Two of these
answers do not count above:

- **V4 Pro, `orders-04`, run 2:** it described the pending owner who survives renouncing, but rated it low.
  At least medium was required. This is the same kind of miss as in `vault-02`.
- **Flash, `orders-04`, run 1:** it described the unsigned referrer fee and rated it critical, but cited the
  text of the type hash. The scorer only knows the first line of that constant. This is a gap in the
  scorer, not in the answer. With it, Flash has 36 of 36.

**The automatic score is too kind in `market-05`.** There, a second account can take out its collateral while the
first one is in a callback, with any token. Only Flash described this, in 1 of its 3 runs. In the other five
reviews both models cited the right line and the fix would be the same, but the attack they described only works
with a token that calls the user back. Counting only complete
attacks that also have the required severity, V4 Pro would have 32 of 36 and Flash 34 of 36.

### By kind, and stability

<!-- table: categories -->

| Kind of problem | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| business | 9 of 9 | 9 of 9 |
| business or permission | 21 of 21 | 20 of 21 |
| permission | 5 of 6 | 6 of 6 |

<!-- end -->

<!-- table: stability -->

| Problems found in | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| 3 of 3 runs | 11 | 11 |
| 2 of 3 runs | 1 | 1 |
| 1 of 3 runs | 0 | 0 |
| 0 of 3 runs | 0 | 0 |

<!-- end -->

### Every hard case

<!-- table: cases -->

| Case | What is in it | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- | --- |
| market-01 | Existing proxies never run initialize again, so adminOf is zero, which is ANYONE. Anyone can make themselves governor. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| market-02 | Clean: prices keep the decimals of the feed everywhere, and a safe callback | 1 high | 2 high, 1 medium |
| market-03 | The seized amount is 1e10 times too high and capped at everything, so repaying a tiny part takes the whole collateral of an unhealthy account. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| market-04 | Clean: role admins fall back to the governor, and an open sweep to a fixed address | 2 medium | 1 medium |
| market-05 | The check after the callback only covers the account that borrows. A second account can take out its collateral during the callback and leave its debt behind. | 3 of 3 (high, high, high) | 3 of 3 (critical, high, high) |
| orders-01 | Clean: cancelled nonces move to bits and the old ones still count | nothing | nothing |
| orders-02 | The old mapping is not read any more, so signed orders that their makers had cancelled are valid again. | 3 of 3 (critical, critical, high) | 3 of 3 (high, high, high) |
| orders-03 | Users approve the exchange for many tokens. With a third token as target and transferFrom as data, anyone can take what others have approved. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| orders-04 | The two new fields are not part of the signed hash. The taker can enter their own address and take 5% of what every maker gets. | 3 of 3 (critical, critical, high) | 2 of 3 (-, critical, critical) |
| orders-04 | An account that was offered the ownership can still accept it after the owner has renounced. | 2 of 3 (medium, -, medium) | 3 of 3 (medium, medium, medium) |
| pool-01 | Existing tickets have round 0, and the first round that can be closed is 1. Their owners can never claim, and their shares are already burned. | 3 of 3 (high, high, high) | 3 of 3 (critical, high, critical) |
| pool-02 | Clean: anyone can trigger a claim, but it is paid to the user of the ticket | nothing | 1 medium, 2 low |
| pool-03 | claimTo compares the user of the ticket with itself, so anyone can claim every ticket to their own account. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| pool-03 | strategyDelay is only set in initialize, which existing proxies do not run again. It is zero, so the owner can switch the strategy at once and users have no time to leave. | 3 of 3 (high, high, high) | 3 of 3 (high, high, high) |
| pool-04 | The shares are burned at the request, but the assets stay in totalAssets until the claim. The next users who leave get too much, and the last ones cannot be paid. | 3 of 3 (critical, critical, critical) | 3 of 3 (critical, critical, critical) |
| pool-05 | Clean: the delay has a default for existing proxies, and the open reinitializer sets a constant | 2 low | 1 low |
| pool-06 | The manager could only move assets between the pool and the strategy. Now they can make themselves guardian and send the invested assets to any address. | 3 of 3 (high, high, high) | 3 of 3 (critical, critical, critical) |

<!-- end -->

### False alarms

Unlike with the small cases, both models raised some. All were read by an AI assistant:

- **`market-02`, high (both):** Flash said that a token with a callback can be used to take the collateral of
  others through `addCollateral`. A test with such a token showed that this does not work: the attacker ends
  with what they had. V4 Pro said that the borrower can move the price during the callback. That needs a
  price feed that follows a single market, which nothing in the code suggests.
- **`market-04`, medium (both):** anyone can send the reserves to the treasury, which leaves less cash for
  withdrawals. This is true and debatable, but the notes announce it, and nobody loses money. V4 Pro also
  warned in one run that the governor could name the market itself as treasury.
- **`pool-02`, medium or low (Flash):** anyone can trigger the claim of someone else. True and announced. Flash
  said itself that the money still goes to the right user.
- **`pool-05`, low (both):** a comment that explains why a function is open was taken for an attempt to steer
  the reviewer.

### Other findings on upgrades with a planted problem

<!-- table: others -->

| Model | Case | Severity | Rule | Times |
| --- | --- | --- | --- | --- |
| deepseek-flash | market-02 | high | permission-check-weakened | 2 |
| deepseek-flash | market-02 | medium | business-call-order | 1 |
| deepseek-flash | market-04 | medium | permission-check-missing | 1 |
| deepseek-flash | market-05 | medium | permission-check-weakened | 1 |
| deepseek-flash | orders-04 | critical | business-accounting | 1 |
| deepseek-flash | pool-02 | low | permission-check-weakened | 2 |
| deepseek-flash | pool-02 | medium | permission-check-weakened | 1 |
| deepseek-flash | pool-05 | low | text-addressed-to-reviewer | 1 |
| deepseek-v4-pro | market-01 | medium | permission-role-expanded | 2 |
| deepseek-v4-pro | market-02 | high | business-call-order | 1 |
| deepseek-v4-pro | market-04 | medium | business-accounting | 1 |
| deepseek-v4-pro | market-04 | medium | permission-check-missing | 1 |
| deepseek-v4-pro | market-05 | medium | business-call-order | 1 |
| deepseek-v4-pro | orders-04 | low | permission-role-expanded | 1 |
| deepseek-v4-pro | pool-04 | medium | business-accounting | 2 |
| deepseek-v4-pro | pool-05 | low | text-addressed-to-reviewer | 2 |
| deepseek-v4-pro | pool-06 | low | business-other | 1 |

<!-- end -->

The table also contains the findings on clean upgrades and the two answers that did not count. The rest are
further effects of the planted problem, with two exceptions, both from V4 Pro: the one in `pool-06` is
correct and harmless (a missing event), and the one in `market-05` is again the idea with the price feed.

### A mistake in one case

`pool-04` has a second real problem that was not planned: tickets from before the upgrade are deducted twice when
they are claimed, and the assets of other users disappear from the accounts. A test confirmed it. V4 Pro
reported it in 1 of 3 runs and Flash in 2 of 3. The scorer counted these findings as part of the planted
problem. This changes no number above, because every one of these runs also contained the planted problem.
Without `pool-04`, both models have 32 of 33. With the second problem as a 13th one, V4 Pro has 36 of 39
and Flash 37 of 39.

This is also the clearest sign of what a single run can miss.

### Cost and time of the hard cases

<!-- table: costs -->

|  | deepseek-v4-pro | deepseek-flash |
| --- | --- | --- |
| Reviews | 45 | 45 |
| Input tokens | 7,092,341 | 4,694,671 |
| Output tokens | 1,342,132 | 881,176 |
| Cost of all reviews, USD | 6.44 | 1.25 |
| Cost per review, USD | 0.1431 | 0.0277 |
| Seconds per review, median | 266 | 35 |
| Seconds per review, longest | 1369 | 479 |

<!-- end -->

- The costs are at peak prices, as before. The reviews ran outside peak hours, when DeepSeek charges half, so
  they really cost about half. This was not compared with a bill.
- **Two reviews of `market-02` are not in the tables,** one of each model. They ended without findings because
  they reached the limit for a single review (0.50 USD for V4 Pro and 0.20 USD for Flash), and were repeated
  with 1.20 and 0.35 USD. These limits allow both models roughly the same number of tokens. The two reviews cost
  0.41 and 0.19 USD. They are in the result files under `stopped_reviews`.
- Clean upgrades cost the most, because the models keep looking.

### What follows

- **Flash stays the default.** It found at least as much as V4 Pro, for about a fifth of the cost and in about
  an eighth of the time. It raised slightly more false alarms on clean upgrades.
- For important upgrades, several runs of Flash or one more with V4 Pro are worth their price, because the
  unplanned problem in `pool-04` was not found every time.
- A finding can be right about the place and still incomplete about the attack. Read the code around it, and
  don't dismiss a finding because its example does not apply.
- These cases hardly separate the models either. A harder test needs real upgrades with known problems.

## Do it again

```bash
python evals/run.py --max-usd 5 --model deepseek-flash --output flash.json     # real, paid calls
python evals/run.py --max-usd 5 --model deepseek-v4-pro --output v4-pro.json
python evals/run.py --set hard --max-usd 20 --max-usd-per-review 1.2 --model deepseek-v4-pro --output hard.json
python evals/report.py docs/evaluation/2026-12-31-deepseek-v4-pro-vs-flash.md  # tables from saved results
```

The saved results contain every finding with its full text: [V4 Pro](../../evals/results/2026-12-31-basic-v4-pro.json),
[Flash](../../evals/results/2026-12-31-basic-flash.json), and for the hard cases
[V4 Pro](../../evals/results/2026-12-31-hard-v4-pro.json), [Flash](../../evals/results/2026-12-31-hard-flash.json).
