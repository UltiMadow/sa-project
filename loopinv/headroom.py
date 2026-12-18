"""Bounded transfers after an exact, completed early BMC prefix."""

from time import monotonic


def early_search(search, bound, child, wall, start):
    """Use the same incremental solver. Only a finished UNSAT depth earns time."""
    ceiling = min(start + .9, start + (wall.deadline-start)/8)
    for depth in range(bound+1):
        if depth:
            search.extend()
        points = search.probe(child)
        if points is not None:
            return points
        search.last_unsat = depth
        now = monotonic()
        # Estimate the cost of reaching the bound. Never restart a timed-out query.
        if depth >= 2 and now < child.deadline < ceiling:
            forecast = (now-start) * (bound+1)/(depth+1)
            child.deadline = max(child.deadline, min(ceiling, start+1.25*forecast))
    return None


def proof_end(start, deadline, original, early):
    """A complete prefix allows a larger last proof slice under the same wall.

    Keep time for deep BMC and the external certificate check. The reserve
    increases with measured prefix cost. Incomplete or truncated probes never
    justify borrowing from completion.
    """
    if not early or not early["completed"]:
        return original
    tail = max(.85, min(1.50, .70+early["elapsed_ms"]/1000))
    cap = min(deadline-tail, start+.90*(deadline-start))
    return max(original, min(cap, original+1.5))
