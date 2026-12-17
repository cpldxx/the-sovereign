"""Small statistics the measurements share: the fact audit's precision and the exam's scores."""

import math

Z = 1.96   # 95 %


def wilson(p: float, n: float) -> tuple[float, float]:
    """The 95 % Wilson score interval of a share p seen in n trials."""
    z2 = Z * Z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)
