"""
Deterministic seeding helpers.

Random instances are generated from a Random object seeded with a string that
combines every parameter that shapes the instance, for example
("gnp", nodes, p, seed). Two consequences:

- the same parameters and seed always give the same instance, in the Solve
  page and in benchmarks alike, so any benchmark row can be reproduced;
- different parameters with the same seed give independent instances.

Python seeds str inputs through SHA-512, so this is stable across runs,
machines and PYTHONHASHSEED values.
"""

from __future__ import annotations

import hashlib
import random
import secrets
from typing import Any


SEED_LIMIT = 2**31


def seed_text(*parts: Any) -> str:
    return "|".join(repr(part) for part in parts)


def rng_for(*parts: Any) -> random.Random:
    return random.Random(seed_text(*parts))


def derive_seed(*parts: Any) -> int:
    digest = hashlib.sha256(seed_text(*parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % SEED_LIMIT


def fresh_seed() -> int:
    return secrets.randbelow(SEED_LIMIT)


def repeat_seed(seed: int, repeat: int) -> int:
    """
    Solver seed of benchmark repeat r; repeat 1 keeps the seed it is given.

    The later seeds are steps of an odd length around SEED_LIMIT, a power of two, so no two
    repeats share a seed. A hash of each repeat would give two of 1000 repeats the same one now and then.
    """

    if repeat <= 1:
        return seed
    step = derive_seed("repeat", seed) | 1
    return (seed + (repeat - 1) * step) % SEED_LIMIT


def solver_run_seed(entry_seed: int | None, benchmark_seed: int, problem: str, params: dict[str, Any], repeat: int) -> int:
    """
    The solver seed of one benchmark run (ADR 0019, ADR 0023).

    An entry with its own random_seed derives from that. One without derives from the benchmark
    seed and the case, never from its place in the solver list, so moving it changes no result.
    params holds only what differs from the defaults (non_default_params), so that a field added
    later changes no seed.
    """

    if entry_seed is None:
        entry_seed = derive_seed("solver", benchmark_seed, problem, sorted(params.items()))
    return repeat_seed(entry_seed, repeat)
