"""The reporting study's scores and figures, computed a second time.

A check on ``commatlas.reporting_scores`` and ``commatlas.reporting_figures``: it is written from
the plan alone (``docs/reporting-study.md``, sections 6, 8 and 10), imports nothing of this project
and uses the standard library only. It works on lists of works, not on counts.

    python scripts/second_reporting_figures.py INPUTS.json --figures F.json --scores S.json

INPUTS.json is the file that ``figures compute`` leaves on the computer. The script prints how far
its figures are from the others and ends with status 1 when a share, a limit or an alpha differs,
or when the limit of a corrected share, which rests on another random draw, differs by more than
``--tolerance`` of its interval's width. A corrected share that hangs on the draw (its interval is
about 50 points wide) may be given by one of the two programs only.
"""

import argparse
import json
import math
import random
import sys

DRAWS = 2000
PERIODS = ["2000-2014", "2015-2019", "2020-2022", "2023-2024", "2025-2026"]
NOT_FOR = {
    "coders": "not_applicable",
    "reliability_reported": "not_applicable",
    "reliability_index": "none",
    "reliability_level": "none",
    "reliability_lowest": "none",
    "reliability_sample": "not_applicable",
    "codebook_shared": "not_applicable",
    "automated_validation": "not_applicable",
}
JOINED = {
    "human_coding": [["qualitative", "none"]],
    "coders": [["two", "three_or_more"]],
    "reliability_reported": [["words_only", "discussion_only", "not_mentioned"]],
    "reliability_index": [
        ["krippendorff_alpha", "kappa", "scott_pi", "other_chance_corrected"],
        ["agreement_only", "not_named"],
    ],
    "reliability_level": [["some_or_range", "overall"]],
    "reliability_lowest": [["from_70_to_79", "from_80"]],
    "reliability_sample": [["size_and_how_chosen", "size_only"]],
    "codebook_shared": [["on_request", "not_mentioned"]],
    "automated_coding": [["prompted_language_model", "machine_learning", "dictionary_or_rules"]],
    "automated_validation": [["other_check", "none_reported"]],
    "data_sharing": [
        ["repository_or_link", "in_article_or_supplement"],
        ["on_request", "not_shared_with_reason", "not_mentioned"],
    ],
    "code_sharing": [
        ["repository_or_link", "in_article_or_supplement"],
        ["on_request", "not_mentioned"],
    ],
    "preregistration": [["link", "claimed"]],
}
SHARED = ["repository_or_link", "in_article_or_supplement"]


# -- the scores -----------------------------------------------------------------------------------


def alpha(pairs):
    """Krippendorff's alpha for two coders and nominal codes, from the coincidence matrix."""
    n = 2 * len(pairs)
    codes = sorted({c for pair in pairs for c in pair})
    observed = sum(2 for a, b in pairs if a != b) / n if n else 0
    totals = [sum((a == c) + (b == c) for a, b in pairs) for c in codes]
    expected = sum(t * (n - t) for t in totals) / (n * (n - 1)) if n > 1 else 0
    return None if expected == 0 else 1 - observed / expected


def join(variable, code):
    for group in JOINED[variable]:
        if code in group:
            return "/".join(group)
    return code


def scored(gold, model, variable, coarser):
    pairs = []
    for work, codes in gold.items():
        a, b = codes[variable], model[work][variable]
        if a is None or b is None or (a == b and a == NOT_FOR.get(variable)):
            continue
        pairs.append((join(variable, a), join(variable, b)) if coarser else (a, b))
    fewest = len(pairs)
    for side in (0, 1):
        codes = [p[side] for p in pairs]
        most = max([codes.count(c) for c in set(codes)] or [0])
        fewest = min(fewest, len(codes) - most)
    value = alpha(pairs)
    return {
        "works": len(pairs),
        "alpha": None if fewest < 5 else value,
        "passes": fewest >= 5 and value is not None and value >= 0.70,
    }


def versions(gold, model, variables):
    used, all_ = {}, {}
    for v in variables:
        full = scored(gold, model, v, False)
        all_[v] = {"full": full}
        used[v] = "full" if full["passes"] else None
        if not full["passes"] and v in JOINED:
            all_[v]["coarser"] = scored(gold, model, v, True)
            if all_[v]["coarser"]["passes"]:
                used[v] = "coarser"
    return used, all_


# -- the main figures: a function of one work's codes, and the variables it needs -----------------


def tells(used, variable, codes):
    """Whether the version in use tells these codes from the others."""
    if used[variable] != "coarser":
        return used[variable] == "full"
    return all(set(g) <= set(codes) or not set(g) & set(codes) for g in JOINED[variable])


def main_figures(used):
    """{name: (the variables needed, a function giving (has it, counts))}, false if not given."""
    one = tells(used, "coders", ["one"])
    empirical = used["empirical"] == "full"
    agreement = ["human_coding", "reliability_reported", *(["coders"] if one else [])]
    basis = ["empirical"] if empirical else []

    def of_all(test):
        def both(c):
            counts = not empirical or c["empirical"] == "empirical"
            return counts and test(c), counts

        return both

    def quantitative(c):
        return c["human_coding"] == "quantitative"

    def figure(c):
        apart = one and c["coders"] == "one"
        return quantitative(c) and c["reliability_reported"] == "figure" and not apart

    def every(c):
        return figure(c) and c["reliability_level"] == "every_variable"

    def codebook(c):
        return c["codebook_shared"] == "link_or_supplement" and c["human_coding"] != "none"

    def compared(c):
        given = c["automated_validation"] == "human_codes_with_figure"
        return given and c["automated_coding"] != "none"

    can = {
        "quantitative": tells(used, "human_coding", ["quantitative"]),
        "figure": tells(used, "reliability_reported", ["figure"]),
        "every": tells(used, "reliability_level", ["every_variable"]),
        "human": tells(used, "human_coding", ["none"]),
        "where": tells(used, "codebook_shared", ["link_or_supplement"]),
        "program": tells(used, "automated_coding", ["none"]),
        "compared": tells(used, "automated_validation", ["human_codes_with_figure"]),
        "data": tells(used, "data_sharing", SHARED),
        "code": tells(used, "code_sharing", SHARED),
        "registered": tells(used, "preregistration", ["none"]),
    }
    first = can["quantitative"] and can["figure"]
    return {
        "agreement_figure": first and (agreement, lambda c: (figure(c), quantitative(c))),
        "agreement_every_variable": first
        and can["every"]
        and ([*agreement, "reliability_level"], lambda c: (every(c), quantitative(c))),
        "codebook_shared": can["human"]
        and can["where"]
        and (
            ["human_coding", "codebook_shared"],
            lambda c: (codebook(c), c["human_coding"] != "none"),
        ),
        "automated_compared": can["program"]
        and can["compared"]
        and (
            ["automated_coding", "automated_validation"],
            lambda c: (compared(c), c["automated_coding"] != "none"),
        ),
        "data_shared": can["data"]
        and ([*basis, "data_sharing"], of_all(lambda c: c["data_sharing"] in SHARED)),
        "code_shared": can["code"]
        and ([*basis, "code_sharing"], of_all(lambda c: c["code_sharing"] in SHARED)),
        "preregistration": can["registered"]
        and ([*basis, "preregistration"], of_all(lambda c: c["preregistration"] != "none")),
    }


def part(codes, needed, test):
    """(has it, counts) as numbers; None when a needed code is missing."""
    if any(codes.get(v) is None for v in needed):
        return None
    has, counts = test(codes)
    return float(has), float(counts)


# -- shares and intervals -------------------------------------------------------------------------


def stands_for(cell):
    return cell["frame"] * (cell["tried"] - cell["outside"]) / cell["tried"]


def estimate(cells, rows):
    """The weighted ratio and its 95% limits. ``cells`` is {key: works it stands for}, ``rows`` a
    list of (cell, (has it, counts) or None)."""
    in_cell = {c: [r for k, r in rows if k == c and r is not None] for c in cells}
    weight = {c: cells[c] / len(in_cell[c]) for c in cells}
    top = math.fsum(weight[c] * y for c in cells for y, _ in in_cell[c])
    bottom = math.fsum(weight[c] * x for c in cells for _, x in in_cell[c])
    if bottom == 0:
        return None
    p = top / bottom
    everyone = all(y == x for c in cells for y, x in in_cell[c])
    nobody = top == 0
    seen, even = [], []  # in units of p(1 - p): as the works lie, and as if spread evenly
    for c in cells:
        n, size = len(in_cell[c]), cells[c]
        heavy = size**2 * max(0, 1 - n / size) / n
        even.append(heavy * math.fsum(x for _, x in in_cell[c]) / (n - 1))
        if not nobody and not everyone:
            residuals = [y - p * x for y, x in in_cell[c]]
            middle = math.fsum(residuals) / n
            spread = math.fsum((e - middle) ** 2 for e in residuals) / (n - 1)
            seen.append(heavy * spread / (p * (1 - p)))
    variance = max(math.fsum(seen), math.fsum(even))  # the larger one: the smaller sample size
    if variance == 0:
        return p, p, p
    p = 0.0 if nobody else 1.0 if everyone else p
    n = bottom**2 / variance
    z = 1.959963984540054
    centre = p + z * z / (2 * n)
    reach = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    low, high = (centre - reach) / (1 + z * z / n), (centre + reach) / (1 + z * z / n)
    return p, max(0.0, low), min(1.0, high)


def corrected_ratio(cells, sample, errors):
    """``sample``: {cell: [(term, part)]}; ``errors``: {(group, term): [(cell, dy, dx)]}."""
    everything = sum(cells.values())
    top = bottom = 0.0
    weight, size = {}, dict.fromkeys(errors, 0.0)
    for c, works in sample.items():
        coded = [p for _, p in works if p is not None]
        if not coded:
            return None
        weight[c] = cells[c] / len(coded)
        top += weight[c] * sum(p[0] for p in coded)
        bottom += weight[c] * sum(p[1] for p in coded)
        for term, _ in works:
            if (c[0], term) in size:
                size[c[0], term] += cells[c] / len(works)
    for stratum, rows in errors.items():
        whole = sum(weight[c] for c, _, _ in rows)
        top += size[stratum] * sum(weight[c] * dy for c, dy, _ in rows) / whole
        bottom += size[stratum] * sum(weight[c] * dx for c, _, dx in rows) / whole
    return (top / bottom) if bottom / everything > 1e-12 else None


class Corrected(tuple):
    """A corrected share and its limits; ``on_the_edge`` when another draw may not give it."""

    def __new__(cls, values, on_the_edge):
        made = super().__new__(cls, values)
        made.on_the_edge = on_the_edge
        return made


def corrected(cells, works, mine, true, draws, seed):
    """The corrected share with its bootstrap limits, and whether giving it hangs on the draw: the
    interval is about 50 points wide, or hardly any draw has no denominator. None when a half of a
    group has no gold work, or when most draws have no denominator."""
    sample = {c: [] for c in cells}
    errors = {(g, t): [] for g in {c[0] for c in cells} for t in (0, 1)}
    for w in works:
        c = (w["group"], w["period"])
        if c not in cells:
            continue
        m, t = mine[w["id"]], true.get(w["id"])
        sample[c].append((w["term"], m))
        if m is not None and t is not None:
            errors[w["group"], w["term"]].append((c, t[0] - m[0], t[1] - m[1]))
    for key in [k for k, rows in errors.items() if not rows]:
        if any(c[0] == key[0] and term == key[1] for c in sample for term, _ in sample[c]):
            return None
        del errors[key]
    point = corrected_ratio(cells, sample, errors)
    if point is None:
        return None
    rng = random.Random(seed)
    found = []
    for _ in range(draws):
        again = {c: rng.choices(rows, k=len(rows)) for c, rows in sample.items()}
        wrong = {s: rng.choices(rows, k=len(rows)) for s, rows in errors.items()}
        found.append(corrected_ratio(cells, again, wrong))
    without = found.count(None)
    if without > 0.01 * draws:
        return None
    found = sorted(x for x in found if x is not None)

    def at(q):
        place = q * (len(found) - 1)
        below = int(place)
        above = min(below + 1, len(found) - 1)
        return found[below] * (1 - place + below) + found[above] * (place - below)

    low, high, point = (min(1.0, max(0.0, x)) for x in (at(0.025), at(0.975), point))
    if high - low > 0.55:
        return None
    return Corrected((point, low, high), without > 0 or high - low > 0.45)


# -- everything again -----------------------------------------------------------------------------


def compute(inputs, draws=DRAWS, seed=1, used=None):
    """The versions in use, the scores and the main figures from the plain inputs."""
    works, gold = inputs["works"], inputs["gold"]
    variables = list(works[0]["study"])
    codes = {s: {w["id"]: w[s] for w in works} for s in ("study", "comparison")}
    alphas = {}
    if used is None:
        used, alphas = versions(gold, codes["study"], variables)
    cells = {(c["group"], c["period"]): stands_for(c) for c in inputs["cells"]}
    fewer = {
        (c["group"], c["period"]): stands_for(c["without_largest_journal"]) for c in inputs["cells"]
    }
    at = {w["id"]: (w["group"], w["period"]) for w in works}
    out = {}
    for name, given in main_figures(used).items():
        if not given:
            out[name] = None
            continue
        parts = {s: {i: part(c, *given) for i, c in codes[s].items()} for s in codes}
        rows = {s: [(at[i], p) for i, p in parts[s].items()] for s in codes}
        some = [(at[w["id"]], parts["study"][w["id"]]) for w in works if not w["largest_journal"]]
        true = {i: part(c, *given) for i, c in gold.items()}
        result = {
            "overall": estimate(cells, rows["study"]),
            "comparison": estimate(cells, rows["comparison"]),
            "without_the_largest_journal": estimate(fewer, some),
            "corrected": corrected(cells, works, parts["study"], true, draws, seed),
        }
        for p in PERIODS:
            period = {c: n for c, n in cells.items() if c[1] == p}
            result[p] = estimate(period, rows["study"])
        first, last = result[PERIODS[0]], result[PERIODS[-1]]
        if first and last:
            d = last[0] - first[0]
            result["difference"] = (
                d,
                d - math.hypot(last[0] - last[1], first[2] - first[0]),
                d + math.hypot(last[2] - last[0], first[0] - first[1]),
            )
        dense = {"automated_compared": "computational"}.get(name)
        dense = "content_analysis" if name.startswith("agreement") else dense
        if dense:
            inside = {c: n for c, n in cells.items() if c[0] == dense}
            result["corrected_in_group"] = corrected(
                inside, works, parts["study"], true, draws, seed
            )
        out[name] = result
    return used, alphas, out


def of_first(figure):
    """The first program's shares of one main figure, under this script's names."""

    def three(r):
        if r is None or r.get("share", r.get("difference")) is None:
            return None
        return r["share"] if "share" in r else r["difference"], r["low"], r["high"]

    out = {
        "overall": three(figure["overall"]),
        "comparison": three(figure["comparison"]["overall"]),
        "without_the_largest_journal": three(figure["without_the_largest_journal"]["overall"]),
        "corrected": three(figure["corrected"]),
        **{p: three(figure["by_period"][p]) for p in PERIODS},
    }
    if figure["last_period_minus_first"]:
        out["difference"] = three(figure["last_period_minus_first"])
    if "corrected_in_group" in figure:
        out["corrected_in_group"] = three(figure["corrected_in_group"])
    return out


def compare(mine, theirs, tolerance):
    """Every difference between the two programs' main figures, and the largest ones allowed."""
    problems, exact, drawn = [], 0.0, 0.0
    for name, figure in mine.items():
        if (figure is None) == theirs[name]["given"]:
            problems.append(f"{name}: given by one program only")
        if figure is None or not theirs[name]["given"]:
            continue
        other = of_first(theirs[name])
        for what in sorted(set(figure) | set(other)):
            a, b = figure.get(what), other.get(what)
            if (a is None) != (b is None):
                if not getattr(a, "on_the_edge", False):
                    problems.append(f"{name}, {what}: given by one program only")
                continue
            if a is None:
                continue
            gaps = [abs(x - y) for x, y in zip(a, b, strict=True)]
            if what.startswith("corrected"):
                drawn = max(drawn, *gaps[1:])
                if gaps[0] > 2e-6 or max(gaps[1:]) > tolerance * max(0.1, b[2] - b[1]):
                    problems.append(f"{name}, {what}: {a} here, {b} there")
            else:
                exact = max(exact, *gaps)
                if max(gaps) > 2e-6:
                    problems.append(f"{name}, {what}: {a} here, {b} there")
    return problems, exact, drawn


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs")
    parser.add_argument("--figures", required=True)
    parser.add_argument("--scores", required=True)
    parser.add_argument("--tolerance", type=float, default=0.1)
    parser.add_argument("--draws", type=int, default=DRAWS)
    args = parser.parse_args(argv)
    with open(args.inputs, encoding="utf-8") as f:
        inputs = json.load(f)
    with open(args.figures, encoding="utf-8") as f:
        figures = json.load(f)
    with open(args.scores, encoding="utf-8") as f:
        scores = json.load(f)
    used, alphas, mine = compute(inputs, draws=args.draws)
    problems, exact, drawn = compare(mine, figures["main"], args.tolerance)
    for v, by_version in alphas.items():
        if used[v] != scores["variables"][v]["used"]:
            problems.append(f"{v}: another version is in use")
        for version, r in by_version.items():
            other = scores["variables"][v]["study"][version]
            same = (r["alpha"] is None) == (other["alpha"] is None)
            if not same or r["works"] != other["works"]:
                problems.append(f"{v}, {version}: other works or no alpha")
            elif r["alpha"] is not None and abs(r["alpha"] - other["alpha"]) > 1e-9:
                problems.append(f"{v}, {version}: another alpha")
    print(f"{len(alphas)} variables and {len(mine)} main figures computed again")
    print(f"  largest difference of a share or a limit: {exact:.2e}")
    print(f"  largest difference of a corrected share's limit (another draw): {drawn:.4f}")
    for problem in problems:
        print(f"  DIFFERENT: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
