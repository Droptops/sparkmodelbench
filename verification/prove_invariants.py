#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Prove scoped leaderboard contracts over exact numbers and IEEE-754 binary64.

Each proof checks the negation of its contract under explicit assumptions.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from leaderboard import build
from z3 import (And, Float64, FPs, If, Ints, Not, Or, Real, RealVal, Reals, RNE, Solver,
                fpIsInf, fpIsNaN, set_default_rounding_mode, unsat)


def q(value):
    return RealVal(str(value))


def clamp(x, low=0, high=1):
    return If(x < low, low, If(x > high, high, x))


def prove(name, assumptions, property_):
    solver = Solver()
    solver.set(timeout=10000)
    solver.add(*assumptions, ~property_)
    result = solver.check()
    if result != unsat:
        raise AssertionError(f"{name}: {result}: {solver.model() if str(result) == 'sat' else solver.reason_unknown()}")
    print(f"PROVED {name}")


def interval(x, lower=0, upper=1):
    return And(lower <= x, x <= upper)


def main():
    # Link model parameters to the implementation; equations below remain an
    # independently reviewed specification, not a mechanical translation.
    assert build.SCORING_WEIGHTS == dict(quality=25, fidelity=20, c4=20, prefill=15, decode=12, concurrency=8)
    assert build.FIDELITY_DEADBAND_NATS == .015
    assert build.FIDELITY_SPAN_NATS == .12
    assert build.REPLAY_FULL_SPEEDUP == 30
    assert build.REPLAY_INSTANT_TTFT_S == .25

    quality_rate, gate_rate = Reals("quality_rate gate_rate")
    quality = build._quality_points(quality_rate, gate_rate)
    prove("quality in [0,25] given valid pass rates", [interval(quality_rate), interval(gate_rate)], interval(quality, 0, 25))

    set_default_rounding_mode(RNE())
    quality64, gate64 = FPs("quality_binary64 gate_binary64", Float64())
    points64 = build._quality_points(quality64, gate64)
    prove("binary64 production quality formula stays in [0,25]",
          [interval(quality64), interval(gate64)], interval(points64, 0, 25))

    def weighted(c4, c8):
        return build._conc_weighted({"4": {"aggregate_tokens_s": c4}, "8": {"aggregate_tokens_s": c8}})

    c4_rate, c8_rate = Reals("c4_rate c8_rate")
    weighted_rate = weighted(c4_rate, c8_rate)
    prove("exact-real weighted concurrency lies between the two measurements", [],
          Or(interval(weighted_rate, c4_rate, c8_rate), interval(weighted_rate, c8_rate, c4_rate)))

    c4_binary, c8_binary = FPs("c4_binary c8_binary", Float64())
    weighted_binary = weighted(c4_binary, c8_binary)
    prove("binary64 weighted concurrency stays finite and nonnegative",
          [c4_binary >= 0, c8_binary >= 0, Not(fpIsInf(c4_binary)), Not(fpIsInf(c8_binary))],
          And(weighted_binary >= 0, Not(fpIsInf(weighted_binary)), Not(fpIsNaN(weighted_binary))))
    # Equal finite inputs need not produce exactly that input after two rounded multiplies and an add.
    observed = weighted(0.11, 0.11)
    assert observed == math.nextafter(0.11, math.inf)
    print(f"COUNTEREXAMPLE: equal binary64 rates 0.11 give {observed!r}")

    recall, coverage = Reals("recall coverage")
    needles = 12 * recall * (q(.85) + q(.15) * coverage)
    prove("needle score in [0,12] given valid recall and coverage", [interval(recall), interval(coverage)], interval(needles, 0, 12))

    drift, finite_fraction = Reals("drift finite_fraction")
    excess = If(drift > q(.015), drift - q(.015), 0)
    fidelity = 4 * clamp(1 - excess / q(.12)) * finite_fraction
    prove("NLL bucket in [0,4]", [drift >= 0, interval(finite_fraction)], interval(fidelity, 0, 4))
    scored, rejected = Reals("scored_tokens rejected_tokens")
    fraction = scored / (scored + rejected)
    prove("finite-token share is positive and equals the complement of the rejected share",
          [scored > 0, rejected >= 0],
          And(fraction > 0, fraction <= 1, fraction == 1 - rejected / (scored + rejected)))
    prove("NLL deadband earns 4 with all finite tokens", [interval(drift, 0, q(.015)), finite_fraction == 1], fidelity == 4)
    prove("NLL drift >= .135 earns zero", [drift >= q(.135), interval(finite_fraction)], fidelity == 0)
    delta = Real("delta")
    abs_delta = If(delta < 0, -delta, delta)
    negated_abs = If(-delta < 0, delta, -delta)
    prove("absolute NLL drift is symmetric", [], abs_delta == negated_abs)
    drift2 = Real("drift2")
    excess2 = If(drift2 > q(.015), drift2 - q(.015), 0)
    fidelity2 = 4 * clamp(1 - excess2 / q(.12)) * finite_fraction
    prove("larger finite NLL drift cannot improve fidelity", [0 <= drift, drift <= drift2, interval(finite_fraction)], fidelity2 <= fidelity)

    wall, gap, complete = Reals("wall_ratio gap_ratio completion_rate")
    c4 = 14 * wall + 3 * gap + 3 * complete
    thinking_c4 = 17 * wall + 3 * complete
    prove("both C4 policies in [0,20]", [interval(wall), interval(gap), interval(complete)], And(interval(c4, 0, 20), interval(thinking_c4, 0, 20)))

    cold_average, depth_coverage, replay = Reals("cold_average depth_coverage replay_score_fraction")
    prefill = 9 * cold_average * (q(.85) + q(.15) * depth_coverage) + 6 * replay
    prove("prefill in [0,15] given valid component fractions", [interval(cold_average), interval(depth_coverage), interval(replay)], interval(prefill, 0, 15))

    components = [Real(name + "_pillar") for name in build.SCORING_WEIGHTS]
    caps = list(build.SCORING_WEIGHTS.values())
    prove("SparkIndex exact-real sum in [0,100]", [interval(x, 0, cap) for x, cap in zip(components, caps)], interval(sum(components), 0, 100))

    depth, reserve, limit = Ints("depth reserve context_limit")
    admitted = depth + reserve <= limit
    prove("admitted target depth leaves output reserve", [depth >= 0, reserve >= 0, limit > 0, admitted], limit - depth >= reserve)

    n1, n2, lo, hi = Reals("nll_mean_1 nll_mean_2 minimum maximum")
    weight = Real("token_weight")
    pooled = weight * n1 + (1 - weight) * n2
    prove("pooled NLL lies between chunk means", [interval(weight), interval(n1, lo, hi), interval(n2, lo, hi)], interval(pooled, lo, hi))
    # One axis of the CSS translate(clamp(...)) in site/app.js showTooltip.
    # When both margins fit, CSS clamp and the ordered-bounds clamp agree.
    pointer, size, viewport = Reals("pointer tooltip_size viewport")
    margin = 14
    position = clamp(pointer + margin, margin, viewport - size - margin)
    prove("tooltip fits between both viewport margins on either axis",
          [size >= 0, size + 2 * margin <= viewport],
          And(position >= margin, position + size <= viewport - margin))
    print("17 contracts proved (15 exact arithmetic, 2 binary64).")


if __name__ == "__main__":
    main()
