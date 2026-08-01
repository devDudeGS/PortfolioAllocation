from __future__ import annotations

import csv
from dataclasses import dataclass, field
import os
import numpy as np
from numpy.typing import NDArray

# CSV format requirements:
#   Column 1:   "security_type" — asset class labels (e.g. total_stock, gold)
#   Column 2:   "ideal_portfolio" — target allocation proportions (should sum to 1.0)
#   Columns 3+: Account holding values plus IRA fund tickers, with these naming conventions:
#       - IRA holdings:   "ira_<person>"        (e.g. ira_greg, ira_jasmin)
#       - 401k holdings:  "401k_<person>"       (e.g. 401k_greg, 401k_jasmin)
#       - IRA fund names: "ira_fund_<person>"   (e.g. ira_fund_greg) — ticker symbols
#                          for each asset class in that IRA. Use "N/A" where unavailable.
#   A value of 0 in an account column means that asset class is unavailable in that account.
#   Rows named "cash" and "monthly" are ignored by this script.
#   Any "ira_prices_<person>" columns are ignored by this script (dollars only, no shares).
#
# This is the ANNUAL rebalancing-prep script. It produces two outputs:
#   Job 1 — For each 401(k): target percentages across its AVAILABLE asset classes,
#           renormalized to sum to 100% and proportional to the ideal allocation.
#   Job 2 — For each IRA: which funds are oversubscribed and how many dollars to SELL,
#           so the companion monthly buy-script can do its job cleanly afterward.
# Buying is out of scope — the companion script handles monthly contributions.

DATA_FILE = os.path.join(os.path.dirname(__file__), "data", "RetirementData.csv")

IGNORED_ROWS = {"cash", "monthly"}
TOL = 1e-9  # dollar comparison tolerance


@dataclass
class Account:
    """One account column: its label, kind, holdings per asset class, and (IRAs) fund tickers."""

    person: str
    kind: str                  # "ira" or "401k"
    holdings: NDArray          # dollars per asset class, aligned with class_names
    funds: list[str]           # ticker per asset class ("" if none), aligned with class_names
    cash: float = 0.0          # uninvested cash in this account (not an asset class)

    @property
    def label(self) -> str:
        kind_str = "IRA" if self.kind == "ira" else "401(k)"
        return f"{self.person.capitalize()}'s {kind_str}"

    @property
    def total(self) -> float:
        # Includes cash: this money will be deployed into asset classes, so it counts
        # toward the account's size for grand-total and proportional-split purposes.
        return float(np.sum(self.holdings)) + self.cash


@dataclass
class K401Target:
    """A 401(k)'s target allocation across the asset classes it can actually hold."""

    label: str
    class_names: list[str]
    percentages: NDArray       # sums to 100.0, aligned with class_names


@dataclass
class SellInstruction:
    """A single 'sell $X of this fund in this IRA' recommendation."""

    account_label: str
    fund: str
    asset_class: str
    dollars_to_sell: float
    current_dollars: float
    target_dollars: float


def prepare_rebalance() -> None:
    """Orchestrates the annual rebalancing prep and prints results."""
    raw = get_data()
    class_names, ideal, accounts = parse_csv(raw)

    iras = [a for a in accounts if a.kind == "ira"]
    k401s = [a for a in accounts if a.kind == "401k"]

    # Job 1: 401(k) target percentages.
    k401_targets = compute_401k_targets(class_names, ideal, k401s)

    # Job 2: IRA sells, measured AFTER notionally rebalancing the 401ks to their targets.
    post_k401s = rebalanced_401ks(class_names, ideal, k401s)
    sells = compute_ira_sells(class_names, ideal, iras, post_k401s)

    print_results(k401_targets, sells)


def get_data() -> NDArray:
    """Reads the retirement CSV and returns its contents as a numpy array of strings."""
    with open(DATA_FILE, "r") as file:
        data = list(csv.reader(file))
    return np.array(data)


def parse_csv(raw: NDArray) -> tuple[list[str], NDArray, list[Account]]:
    """Parses the CSV into asset-class names, ideal proportions, and a list of Accounts.

    Skips 'cash'/'monthly' rows and ignores ira_prices_* columns.
    """
    headers = raw[0].tolist()

    # Which rows are real asset classes.
    asset_rows = [i for i in range(1, len(raw)) if raw[i, 0] not in IGNORED_ROWS]
    class_names = [raw[i, 0] for i in asset_rows]
    ideal = np.array([float(raw[i, 1]) for i in asset_rows])

    # Locate the cash row (if any) so we can fold each account's cash into its total.
    # Cash is NOT an asset class — it's uninvested money that counts toward account size.
    cash_row = next((i for i in range(1, len(raw)) if raw[i, 0] == "cash"), None)

    proportion_sum = round(float(np.sum(ideal)), 6)
    if proportion_sum != 1.0:
        raise ValueError(
            f"ideal_portfolio proportions should sum to 1.0 but sum to {proportion_sum}. "
            f"Check {DATA_FILE}."
        )

    # Map person -> fund-ticker column, so we can attach tickers to IRA accounts.
    fund_col_by_person: dict[str, int] = {}
    for i, h in enumerate(headers):
        if i >= 2 and h.startswith("ira_fund_"):
            fund_col_by_person[h[len("ira_fund_"):]] = i

    accounts: list[Account] = []
    for i, h in enumerate(headers):
        if i < 2:
            continue
        if h.startswith("ira_prices_") or h.startswith("ira_fund_"):
            continue
        if h.startswith("ira_"):
            person, kind = h[len("ira_"):], "ira"
        elif h.startswith("401k_"):
            person, kind = h[len("401k_"):], "401k"
        else:
            continue  # unknown/other holding column — ignore

        holdings = np.array([float(raw[r, i]) for r in asset_rows])

        cash = float(raw[cash_row, i]) if cash_row is not None else 0.0

        funds = [""] * len(class_names)
        if kind == "ira" and person in fund_col_by_person:
            fc = fund_col_by_person[person]
            funds = [
                "" if raw[r, fc] in ("", "N/A") else raw[r, fc]
                for r in asset_rows
            ]

        accounts.append(
            Account(person=person, kind=kind, holdings=holdings, funds=funds, cash=cash)
        )

    if not any(a.kind == "ira" for a in accounts):
        raise ValueError(f"No IRA holding columns (ira_*) found in {DATA_FILE}.")

    return class_names, ideal, accounts


def compute_401k_targets(
    class_names: list[str], ideal: NDArray, k401s: list[Account]
) -> list[K401Target]:
    """Job 1: for each 401(k), renormalize ideal proportions over its available classes.

    'Available' = the asset class's holding value in that account is non-zero.
    Output percentages sum to 100% and preserve the ideal ratios among available classes.
    """
    targets: list[K401Target] = []
    for acct in k401s:
        available = acct.holdings != 0
        if not np.any(available):
            continue
        avail_ideal = ideal[available]
        exact = avail_ideal / np.sum(avail_ideal) * 100

        # Largest-remainder rounding: floor to 2 decimals, then hand the leftover
        # hundredths to the entries with the biggest remainders, so the printed
        # percentages always sum to exactly 100.00.
        floored = np.floor(exact * 100) / 100
        shortfall_cents = int(round((100.0 - np.sum(floored)) * 100))
        remainders = exact - floored
        for i in np.argsort(-remainders)[:shortfall_cents]:
            floored[i] += 0.01
        pcts = np.round(floored, 2)

        names = [n for n, a in zip(class_names, available) if a]
        targets.append(K401Target(label=acct.label, class_names=names, percentages=pcts))
    return targets


def rebalanced_401ks(
    class_names: list[str], ideal: NDArray, k401s: list[Account]
) -> list[Account]:
    """Returns copies of the 401(k) accounts with holdings set to their Job-1 targets.

    Each account's total balance is preserved; only its internal distribution changes.
    """
    result: list[Account] = []
    for acct in k401s:
        available = acct.holdings != 0
        if not np.any(available):
            result.append(acct)
            continue
        avail_ideal = np.where(available, ideal, 0.0)
        # Redistribute only the invested asset dollars (not cash) across available classes.
        # 401ks are expected to be cashless, but this stays correct even if one isn't.
        asset_total = float(np.sum(acct.holdings))
        new_holdings = asset_total * avail_ideal / np.sum(avail_ideal)
        result.append(
            Account(
                person=acct.person, kind=acct.kind,
                holdings=new_holdings, funds=acct.funds, cash=acct.cash,
            )
        )
    return result


def compute_ira_sells(
    class_names: list[str],
    ideal: NDArray,
    iras: list[Account],
    post_k401s: list[Account],
) -> list[SellInstruction]:
    """Job 2: determine which IRA funds to sell, and by how many dollars.

    Per asset class:
      1. Grand total across ALL accounts (post-401k-rebalance) -> ideal class total.
      2. IRA-target for the class = ideal class total - fixed 401k holdings of it.
      3. Split the IRA-target across IRAs proportional to each IRA's total balance.
      4. Only if the class's current IRA total exceeds its IRA-target do we sell.
      5. The CLASS EXCESS (current IRA total - IRA target) is sold from funds
         above their proportional share, pro-rata to their surpluses. Funds
         at/under their share are untouched (buying is another script's job).
    """
    all_accounts = iras + post_k401s
    grand_total = sum(a.total for a in all_accounts)
    ideal_class_totals = ideal * grand_total

    ira_grand_total = sum(a.total for a in iras)

    sells: list[SellInstruction] = []

    for c, class_name in enumerate(class_names):
        k401_in_class = sum(float(a.holdings[c]) for a in post_k401s)
        ira_target_total = max(ideal_class_totals[c] - k401_in_class, 0.0)

        current_ira_total = sum(float(a.holdings[c]) for a in iras)
        excess = current_ira_total - ira_target_total
        if excess <= TOL:
            continue  # not oversubscribed in the IRAs — nothing to sell

        # Surplus per IRA fund = how far above its proportional share it sits.
        # We shed exactly the CLASS excess, drawn from over-share funds in
        # proportion to their surpluses. When no fund is under its share, the
        # total surplus equals the excess, so each over-share fund sells its
        # full surplus (down to its proportional target). When some funds are
        # UNDER their share, total surplus exceeds the class excess — selling
        # each over-share fund all the way to its target would overshoot, so
        # sells are scaled down to shed only the excess. (Under-share funds are
        # never bought up here; buying is the monthly script's job.)
        surpluses: list[float] = []
        for acct in iras:
            share = (acct.total / ira_grand_total) if ira_grand_total > 0 else 0.0
            fund_target = ira_target_total * share
            surpluses.append(max(float(acct.holdings[c]) - fund_target, 0.0))
        total_surplus = sum(surpluses)
        if total_surplus <= TOL:
            continue  # class excess exists but no individual fund is over-share
        scale = min(excess / total_surplus, 1.0)

        for acct, surplus in zip(iras, surpluses):
            if surplus <= TOL:
                continue
            dollars = round(surplus * scale, 2)
            if dollars <= 0:
                continue
            current = float(acct.holdings[c])
            sells.append(
                SellInstruction(
                    account_label=acct.label,
                    fund=acct.funds[c],
                    asset_class=class_name,
                    dollars_to_sell=dollars,
                    current_dollars=round(current, 2),
                    target_dollars=round(current - dollars, 2),
                )
            )
    return sells


def print_results(k401_targets: list[K401Target], sells: list[SellInstruction]) -> None:
    """Prints the 401(k) target percentages and the IRA sell list."""
    print()
    print("=" * 64)
    print("  401(k) TARGET ALLOCATIONS  (set each account to these)")
    print("=" * 64)
    for t in k401_targets:
        width = max(len(n) for n in t.class_names)
        print(f"\n{t.label}")
        for name, pct in zip(t.class_names, t.percentages):
            print(f"  {name:<{width}}  {pct:6.2f}%")
        print(f"  {'total':<{width}}  {np.sum(t.percentages):6.2f}%")

    print()
    print("=" * 64)
    print("  IRA SELL RECOMMENDATIONS  (annual rebalance)")
    print("=" * 64)
    if not sells:
        print("\n  Nothing oversubscribed — no sells needed.")
    else:
        by_account: dict[str, list[SellInstruction]] = {}
        for s in sells:
            by_account.setdefault(s.account_label, []).append(s)
        for account, items in by_account.items():
            print(f"\n{account}")
            for s in items:
                fund_str = f"{s.fund} " if s.fund else ""
                print(
                    f"  Sell ${s.dollars_to_sell:,.2f} of {fund_str}({s.asset_class})"
                    f"  [${s.current_dollars:,.2f} -> ${s.target_dollars:,.2f}]"
                )
    print()


if __name__ == "__main__":
    prepare_rebalance()