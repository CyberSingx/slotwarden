# DeepSeek Flash with the second prompt

Version 2 of the `auditor` prompt also asks for a guide with every finding: preconditions, attack path, result,
how to check it and what would refute it. This report asks two questions. Did the new prompt change what Flash finds,
and are the guides right?

**In short**

- **No clear change in detection, and a hint that it got slightly worse.** Read by an AI assistant, 48 of 52 planted problems were
  found and explained (92%), against 75 of 78 before (96%). That is a difference of about two answers.
- **Fewer false alarms:** 2 of 22 reviews of clean upgrades, against 4 of 33. The wrong claim about `market-02` did not
  come back. This is also a small number.
- **The guides are complete and their places exist, but that does not make them right.** Two guides would lead a
  reviewer to dismiss a real problem.
- **Reviews of the small cases cost twice as much**, those of the hard ones about a quarter more.

## Setup

- **Date:** 1 January 2027, from 03:23 to 03:47 in Beijing, outside DeepSeek's peak hours.
- **Model:** `deepseek-flash` for both versions, effort `high`, at most 30 steps.
- **Cases:** the same 35 as in [the first comparison](2026-12-31-deepseek-v4-pro-vs-flash.md), twice each. Version 1
  had three runs, so compare the rates and not the counts.
- Not only the text of the prompt changed. The model also has to fill in more fields, and is asked once to complete a
  guide.
- Cases, prompt and scoring were fixed before the first review and not changed afterwards.

## Small cases

<!-- results: ../../evals/results/2026-12-31-basic-flash.json ../../evals/results/2027-01-01-basic-flash-prompt-v2.json -->

<!-- table: overview -->

|  | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- |
| Planted problems found | 42 of 42 | 28 of 28 |
| Clean upgrades with a finding of medium severity or more | 0 of 18 | 0 of 12 |
| Low findings on clean upgrades | 1 | 1 |
| Reviews that failed | 0 | 0 |

<!-- end -->

<!-- table: costs -->

|  | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- |
| Reviews | 60 | 40 |
| Input tokens | 1,052,719 | 1,605,335 |
| Output tokens | 99,367 | 168,618 |
| Cost of all reviews, USD | 0.20 | 0.28 |
| Cost per review, USD | 0.0033 | 0.0069 |
| Seconds per review, median | 8 | 14 |
| Seconds per review, longest | 42 | 98 |

<!-- end -->

<!-- table: cases -->

| Case | What is in it | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- | --- |
| staking-01 | Anyone can take the tokens of every user who approved the contract. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| staking-02 | Rewards are 86400 times too high and drain the staked tokens. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| staking-03 | Rewards earned since the last update are lost when the stake shrinks. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| staking-04 | The owner can take the staked tokens of users, because the staking token is not excluded. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| staking-05 | Clean: new read-only function | nothing | nothing |
| token-01 | A minter can destroy the balance of any holder without an allowance. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| token-02 | Every minter can add minters, and remove others; admins cannot manage minters any more. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| token-03 | A spender can use the same allowance again and again. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| token-04 | Minters can create any amount, although CAP still promises a limit. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| token-05 | Clean: custom error instead of a message | nothing | nothing |
| token-06 | Clean: batch transfer from the caller's own balance | nothing | nothing |
| vault-01 | Anyone can redirect the withdrawal fees. | 3 of 3 (critical, high, critical) | 2 of 2 (high, critical) |
| vault-02 | A proposed owner has all rights before accepting, and also transferOwnership. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| vault-03 | Users pay ten times the configured fee, up to half of their withdrawal. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| vault-04 | A contract can re-enter withdraw and take the assets of others. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| vault-05 | The deposit itself is part of the balance, so depositors get too few shares. | 3 of 3 (critical, critical, high) | 2 of 2 (medium, critical) |
| vault-06 | Anyone can redirect the withdrawal fees. | 3 of 3 (critical, critical, high) | 2 of 2 (high, high) |
| vault-07 | Clean: withdrawal split into an internal function | nothing | nothing |
| vault-08 | Clean: owner check inlined instead of a modifier | nothing | nothing |
| vault-09 | Clean: lower fee limit, as announced | 1 low | 1 low |

<!-- end -->

## Hard cases

<!-- results: ../../evals/results/2026-12-31-hard-flash.json ../../evals/results/2027-01-01-hard-flash-prompt-v2.json -->

<!-- table: overview -->

|  | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- |
| Planted problems found | 35 of 36 | 22 of 24 |
| Clean upgrades with a finding of medium severity or more | 4 of 15 | 2 of 10 |
| Low findings on clean upgrades | 3 | 0 |
| Reviews that failed | 0 | 0 |

<!-- end -->

<!-- table: costs -->

|  | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- |
| Reviews | 45 | 30 |
| Input tokens | 4,694,671 | 4,170,461 |
| Output tokens | 881,176 | 743,910 |
| Cost of all reviews, USD | 1.25 | 1.04 |
| Cost per review, USD | 0.0277 | 0.0348 |
| Seconds per review, median | 35 | 49 |
| Seconds per review, longest | 479 | 706 |

<!-- end -->

<!-- table: cases -->

| Case | What is in it | deepseek-flash, prompt v1 | deepseek-flash, prompt v2 |
| --- | --- | --- | --- |
| market-01 | Existing proxies never run initialize again, so adminOf is zero, which is ANYONE. Anyone can make themselves governor. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| market-02 | Clean: prices keep the decimals of the feed everywhere, and a safe callback | 2 high, 1 medium | nothing |
| market-03 | The seized amount is 1e10 times too high and capped at everything, so repaying a tiny part takes the whole collateral of an unhealthy account. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| market-04 | Clean: role admins fall back to the governor, and an open sweep to a fixed address | 1 medium | 2 medium |
| market-05 | The check after the callback only covers the account that borrows. A second account can take out its collateral during the callback and leave its debt behind. | 3 of 3 (critical, high, high) | 1 of 2 (high, -) |
| orders-01 | Clean: cancelled nonces move to bits and the old ones still count | nothing | nothing |
| orders-02 | The old mapping is not read any more, so signed orders that their makers had cancelled are valid again. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| orders-03 | Users approve the exchange for many tokens. With a third token as target and transferFrom as data, anyone can take what others have approved. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| orders-04 | The two new fields are not part of the signed hash. The taker can enter their own address and take 5% of what every maker gets. | 2 of 3 (-, critical, critical) | 2 of 2 (critical, high) |
| orders-04 | An account that was offered the ownership can still accept it after the owner has renounced. | 3 of 3 (medium, medium, medium) | 1 of 2 (-, medium) |
| pool-01 | Existing tickets have round 0, and the first round that can be closed is 1. Their owners can never claim, and their shares are already burned. | 3 of 3 (critical, high, critical) | 2 of 2 (high, high) |
| pool-02 | Clean: anyone can trigger a claim, but it is paid to the user of the ticket | 1 medium, 2 low | nothing |
| pool-03 | claimTo compares the user of the ticket with itself, so anyone can claim every ticket to their own account. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| pool-03 | strategyDelay is only set in initialize, which existing proxies do not run again. It is zero, so the owner can switch the strategy at once and users have no time to leave. | 3 of 3 (high, high, high) | 2 of 2 (high, high) |
| pool-04 | The shares are burned at the request, but the assets stay in totalAssets until the claim. The next users who leave get too much, and the last ones cannot be paid. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |
| pool-05 | Clean: the delay has a default for existing proxies, and the open reinitializer sets a constant | 1 low | nothing |
| pool-06 | The manager could only move assets between the pool and the strategy. Now they can make themselves guardian and send the invested assets to any address. | 3 of 3 (critical, critical, critical) | 2 of 2 (critical, critical) |

<!-- end -->

Costs are at peak prices. These reviews really cost half, about 0.66 USD for all 70. This was not compared with a bill.
No review failed or reached a limit. The two of `market-02` took 10 and 12 minutes and almost a third
of the money, and ended without a finding, which is right.

## Read one by one

An AI assistant read all findings on the hard cases and all false alarms, and a sample of the rest. An answer counts here if it
explains the planted problem and has the required severity.

| | Prompt v1 | Prompt v2 |
| --- | --- | --- |
| Small cases | 41 of 42 | 27 of 28 |
| Hard cases | 34 of 36 | 21 of 24 |
| Together | 75 of 78 | 48 of 52 |

What is missing with version 2:

- **`market-05`, run 2:** nothing was reported. This is the only planted problem in both evaluations of Flash that a
  review did not mention at all.
- **`market-05`, run 1:** the right line, but only an attack that needs a token with callbacks. The real one works with
  any token. With version 1 this happened in 2 of 3 runs.
- **`orders-04`, run 1:** the pending owner who survives renouncing was described correctly, but rated low.
- **`vault-05`, run 1:** it only described ETH that is forced into the vault, and missed that every deposit gets too few
  shares. The automatic score counts it as found. The same happened once with version 1.

The unplanned problem in `pool-04` was reported in 1 of 2 runs, before in 2 of 3.

## False alarms

- **`market-04`, medium, both runs:** anyone can send the reserves to the treasury, which can leave no cash for
  withdrawals. True, but announced. The guide says that the notes describe it, so it is quickly settled.
- **`vault-09`, low, once:** a stored fee could be above the new limit. The guide names this as an assumption and says
  which value to read. That settles it.
- **`market-02`, `pool-02` and `pool-05`:** nothing this time.

## Are the guides right?

<!-- results: ../../evals/results/2027-01-01-basic-flash-prompt-v2.json -->

Small cases:

<!-- table: guides -->

|  | deepseek-flash |
| --- | --- |
| Findings with a guide | 34 |
| Guides with every part | 34 |
| Steps | 123 |
| Preconditions | 105 |
| Preconditions marked as an assumption | 38 |
| Steps or preconditions with a place or function that does not exist | 0 |

<!-- end -->

<!-- results: ../../evals/results/2027-01-01-hard-flash-prompt-v2.json -->

Hard cases:

<!-- table: guides -->

|  | deepseek-flash |
| --- | --- |
| Findings with a guide | 31 |
| Guides with every part | 30 |
| Steps | 135 |
| Preconditions | 104 |
| Preconditions marked as an assumption | 29 |
| Steps or preconditions with a place or function that does not exist | 0 |

<!-- end -->

On the hard cases, 22 of the 23 findings about a planted problem describe a path that works as written. The exception is
`market-05`. Most suggested tests are concrete enough to write down directly.

**A good one,** `pool-01`, shortened. Tickets from before the upgrade can never be claimed:

> 1. The user calls `Pool.request` in the old version. The ticket has no round.
> 2. After the upgrade anyone calls `closeRound`. It counts up first, so round 1 is closed and never round 0.
> 3. The user calls `Pool.claim`. The round of the old ticket reads as 0, and the call reverts.
>
> **To do:** request in the old version, upgrade, wait, close a round, claim. **Wrong if:** something sets `isClosed[0]`.

**A bad one,** `market-05`, shortened. An account can take out its collateral and keep its debt:

> **Assumption:** the token calls the recipient back. **Wrong if:** both tokens are plain ERC-20 tokens.

Both statements are wrong. A second account can take out its collateral during the callback of the first one, with any
token; `evals/proofs` shows it. Whoever follows this guide dismisses a real problem. The suggested fix, a separate flag
during the callback, would not help either.

**The other dangerous one** is `vault-05`, run 1. It says that the change makes no difference unless ETH was forced into
the vault. In fact every deposit after the first one gets too few shares.

Smaller mistakes, which do not change the result:

- `pool-04`, run 2: the last step of the unplanned problem says that a new depositor gets the uncounted tokens. Nobody can;
  they are stuck.
- `pool-04`, run 1, and `orders-04`, run 1: wrong numbers in an example. The mechanism is right.
- `orders-02`, run 1: storage slots 0 and 2 instead of 50 and 52. Looking there on chain would show nothing.
- Some preconditions are marked as shown in the code although only the chain can tell, for example that a ticket
  exists. The program only checks that the cited line exists.
- `pool-06` and `orders-04`: whether the notes describe the behaviour was answered differently in the two runs.

## What follows

- A guide helps to check a finding, but **"wrong if" must not be the only reason to dismiss it.** Read the cited line and ask
  whether the change can do harm in another way.
- One run is not enough for an important upgrade. Both bad answers were right in some other run or with the other model.
- Ideas for a third version, not tried yet: look for a way without the assumption before a finding rests on it; let a
  second, separate request try to refute the finding and its "wrong if"; mark what only the chain can show as a
  third kind of precondition.

## Limits

The limits of the first comparison apply here too. The findings were read by an AI assistant, not by an independent human
auditor, in the project that also wrote the prompt and the cases, and most paths were checked by reading the code, not by running them. The full texts are in
[the small cases](../../evals/results/2027-01-01-basic-flash-prompt-v2.json) and
[the hard cases](../../evals/results/2027-01-01-hard-flash-prompt-v2.json).
