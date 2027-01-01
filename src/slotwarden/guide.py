"""Fixed texts that tell a person how to check a finding, or what to do if a check did not run.

They need no language model. Findings of the AI review bring their own guide.
"""

from __future__ import annotations

from slotwarden.models import CheckResult, Finding, ReviewGuide

_LAYOUT = (
    "Compare the row of the storage table with `forge inspect <contract> storage-layout` for both "
    "versions.",
    "Read the slot of the deployed proxy, for example with `cast storage <proxy> <slot>`. Is there "
    "a value that the new version would read with another meaning?",
)
_EMPTY = "The slot was never written on any deployed proxy, or both versions give it one meaning."
_NAMESPACE = (
    "Compute the ERC-7201 location of the namespace yourself and compare it with the code.",
    "Read that location on the deployed proxy. Does it hold data?",
)
_INITIALIZERS = (
    "Read every initializer and reinitializer of the new version, and what each one sets.",
    "Upgrade a fork of the live network with the planned call, then read the state that should "
    "have been set.",
)
_VERSIONS = (
    "Read the initialized version that the deployed proxy stores.",
    "Run the planned upgrade call on a fork of the live network. Does it revert?",
)
_UPGRADE = (
    "Follow the upgrade function of the new version down to the check of the caller.",
    "On a fork, upgrade, then try a second upgrade as a stranger and as the real admin. Only the "
    "admin may succeed.",
)
_UPGRADE_WRONG = "After the upgrade the right account can upgrade again, and nobody else can."

# The longest prefix of a rule wins.
_RULES: dict[str, tuple[tuple[str, ...], str]] = {
    "storage-": (_LAYOUT, _EMPTY),
    "storage-renamed": (
        (
            "Compare how both versions use the variable. Is only the name new?",
            "If the meaning is new, read the slot of the deployed proxy and decide what the old "
            "value would do.",
        ),
        "Both versions use the variable for the same thing.",
    ),
    "storage-gap": (
        (
            "Add up the slots of the new variables and of the gap. Is the sum the same as before?",
            *_LAYOUT[:1],
        ),
        "Every variable behind the gap keeps its slot.",
    ),
    "storage-namespace": (
        _NAMESPACE,
        "The location in the code is right, and no old data is left behind.",
    ),
    "proxy-storage": (
        (
            "Confirm that the given proxy contract is the one that is deployed.",
            "Read the shared slots on the deployed proxy. Who writes them, the proxy or the "
            "implementation?",
        ),
        "The deployed proxy is another contract, or it never uses these slots.",
    ),
    "state-variable-initial-value": (
        (
            "Look for an initializer that sets the same value.",
            "Read the variable on the deployed proxy. Is it the value that the new code expects?",
        ),
        "An initializer sets the value, or the proxy already holds it.",
    ),
    "constructor-writes-state": (
        (
            "Look for an initializer that sets the same variables.",
            "Read these variables through the proxy after an upgrade on a fork.",
        ),
        "The proxy gets the values in another way, or only the implementation needs them.",
    ),
    "implementation-not-locked": (
        (
            "Call the initializer on the implementation itself on a fork. Does it succeed?",
            "Look for delegatecall or selfdestruct that the new owner could reach.",
        ),
        "The initializer reverts on the implementation, or its owner can do no harm there.",
    ),
    "initializer-not-protected": (
        (
            "Call the function twice in a test, the second time as a stranger. Does it revert?",
            "Look for another guard inside the function.",
        ),
        "The second call reverts.",
    ),
    "initializer-missing": (
        (
            "Find out how a new proxy gets its first values.",
            "Will this version only be used for proxies that are already set up?",
        ),
        "No new proxy is planned, or the values are set in another way.",
    ),
    "new-parent": (_INITIALIZERS, "The upgrade itself sets the state of the new base contract."),
    "parent-initializer": (_INITIALIZERS, "The base contract has no state that must be set."),
    "reinitializer-": (_VERSIONS, "The planned call succeeds and sets the new state."),
    "reinitializer-must-run": (
        (
            "Read the upgrade script. Is the call part of the upgrade transaction?",
            "Could a stranger call the function first, and what would they gain?",
        ),
        "The upgrade and the call are one transaction.",
    ),
    "uups-": (_UPGRADE, _UPGRADE_WRONG),
    "oz-": (
        (
            "Read the cited code and the message of OpenZeppelin upgrades-core.",
            "Compare it with the finding of SlotWarden for the same place, if there is one.",
            "If the developers allow this on purpose, ask for the reason in writing.",
        ),
        "The pattern that the tool warns about cannot do harm behind this proxy.",
    ),
    "slither-": (
        (
            "Read the cited code and the message of Slither.",
            "Compare it with the storage table and with the other findings for the same place.",
        ),
        "The storage layout and the initializers show that the case does not apply here.",
    ),
    "text-addressed": (
        (
            "Read the text and ask who wrote it, and why.",
            "Review the code around it without relying on the AI review.",
        ),
        "The text is harmless, and the code around it was read by a person.",
    ),
}
_ANY = (
    (
        "Read the cited code in both versions.",
        "Write a test that shows the impact with the new version and passes with the old one.",
    ),
    "The test cannot be made to show the impact.",
)

_BY_HAND: dict[str, tuple[str, ...]] = {
    "openzeppelin upgrades-core": (
        "Run the check again, or validate the upgrade in the project with the OpenZeppelin "
        "upgrades plugin.",
        "Look for delegatecall, selfdestruct, constructors that set state, and linked libraries in "
        "the new version.",
    ),
    "slither upgradeability": (
        "Run `slither-check-upgradeability` on both versions yourself.",
        "Look for functions of the proxy and of the implementation with the same selector.",
    ),
    "ai review": (
        "For every changed function: who can call it now, and who could before?",
        "For every removed or changed check: what did it prevent, and does something else do so?",
        "Follow the assets: does the accounting match the balance after each changed function?",
        "Which values that users already have on chain does the new code read differently?",
    ),
}
_RUN_AGAIN = ("Find out why it did not run, and run the audit again.",)


def with_guide(finding: Finding) -> Finding:
    if finding.guide is not None:
        return finding
    prefixes = [prefix for prefix in _RULES if finding.rule.startswith(prefix)]
    checks, refuted_if = _RULES[max(prefixes, key=len)] if prefixes else _ANY
    guide = ReviewGuide(checks=checks, refuted_if=refuted_if)
    return finding.model_copy(update={"guide": guide})


def by_hand(check: CheckResult) -> CheckResult:
    if not check.is_gap:
        return check
    advice = _BY_HAND.get(check.name.lower(), _RUN_AGAIN)
    return check.model_copy(update={"by_hand": advice})
