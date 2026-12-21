"""Assignment helpers for tracker candidates. NumPy-only, commercially usable."""

from __future__ import annotations

import numpy as np


def greedy_assignment(cost: np.ndarray, thresh: float) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Greedy assignment on cost (lower better). Accept match if cost <= thresh."""
    if cost.size == 0:
        return [], list(range(cost.shape[0])), list(range(cost.shape[1]))
    matches: list[tuple[int, int]] = []
    used_r: set[int] = set()
    used_c: set[int] = set()
    flat = [(float(cost[r, c]), r, c) for r in range(cost.shape[0]) for c in range(cost.shape[1])]
    flat.sort()
    for val, r, c in flat:
        if r in used_r or c in used_c:
            continue
        if val > thresh:
            break
        matches.append((r, c))
        used_r.add(r)
        used_c.add(c)
    unmatched_r = [i for i in range(cost.shape[0]) if i not in used_r]
    unmatched_c = [j for j in range(cost.shape[1]) if j not in used_c]
    return matches, unmatched_r, unmatched_c


def hungarian_assignment(cost: np.ndarray, thresh: float) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Minimum-cost assignment (Kuhn-Munkres) then reject pairs above thresh."""
    if cost.size == 0:
        return [], list(range(cost.shape[0])), list(range(cost.shape[1]))
    n_r, n_c = cost.shape
    n = max(n_r, n_c)
    padded = np.full((n, n), 1e6, dtype=np.float64)
    padded[:n_r, :n_c] = np.asarray(cost, dtype=np.float64)
    row_ind, col_ind = _munkres(padded)
    matches: list[tuple[int, int]] = []
    used_r: set[int] = set()
    used_c: set[int] = set()
    for r, c in zip(row_ind, col_ind, strict=False):
        if r >= n_r or c >= n_c:
            continue
        if float(cost[r, c]) > thresh:
            continue
        matches.append((int(r), int(c)))
        used_r.add(int(r))
        used_c.add(int(c))
    unmatched_r = [i for i in range(n_r) if i not in used_r]
    unmatched_c = [j for j in range(n_c) if j not in used_c]
    return matches, unmatched_r, unmatched_c


def _munkres(cost: np.ndarray) -> tuple[list[int], list[int]]:
    """Square Kuhn-Munkres. Sufficient for per-frame track counts."""
    a = cost.copy()
    n = a.shape[0]
    a -= a.min(axis=1, keepdims=True)
    a -= a.min(axis=0, keepdims=True)
    star = np.zeros((n, n), dtype=bool)
    prime = np.zeros((n, n), dtype=bool)
    row_cov = np.zeros(n, dtype=bool)
    col_cov = np.zeros(n, dtype=bool)
    for i in range(n):
        for j in range(n):
            if a[i, j] == 0 and not row_cov[i] and not col_cov[j]:
                star[i, j] = True
                row_cov[i] = True
                col_cov[j] = True
    row_cov[:] = False
    col_cov[:] = star.any(axis=0)

    def cover_columns() -> None:
        col_cov[:] = star.any(axis=0)

    while int(col_cov.sum()) < n:
        z = _find_uncovered_zero(a, row_cov, col_cov)
        while z is None:
            m = _min_uncovered(a, row_cov, col_cov)
            a[row_cov, :] += m
            a[:, ~col_cov] -= m
            z = _find_uncovered_zero(a, row_cov, col_cov)
        i, j = z
        prime[i, j] = True
        star_col = np.flatnonzero(star[i])
        if star_col.size:
            row_cov[i] = True
            col_cov[int(star_col[0])] = False
        else:
            path = [(i, j)]
            while True:
                star_row = np.flatnonzero(star[:, path[-1][1]])
                if star_row.size == 0:
                    break
                r = int(star_row[0])
                path.append((r, path[-1][1]))
                prime_col = np.flatnonzero(prime[r])
                c = int(prime_col[0])
                path.append((r, c))
            for r, c in path:
                star[r, c] = not star[r, c]
            prime[:, :] = False
            row_cov[:] = False
            cover_columns()
    rows: list[int] = []
    cols: list[int] = []
    for i in range(n):
        js = np.flatnonzero(star[i])
        if js.size:
            rows.append(i)
            cols.append(int(js[0]))
    return rows, cols


def _find_uncovered_zero(a: np.ndarray, row_cov: np.ndarray, col_cov: np.ndarray) -> tuple[int, int] | None:
    for i in range(a.shape[0]):
        if row_cov[i]:
            continue
        for j in range(a.shape[1]):
            if not col_cov[j] and a[i, j] == 0:
                return i, j
    return None


def _min_uncovered(a: np.ndarray, row_cov: np.ndarray, col_cov: np.ndarray) -> float:
    vals = a[~row_cov][:, ~col_cov]
    if vals.size == 0:
        return 0.0
    return float(vals.min())
