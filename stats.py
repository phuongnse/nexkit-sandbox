"""Small statistics helpers for the NexKit sandbox: means, spreads and percentiles."""

import math
from collections import Counter

__all__ = [
    "mean",
    "median",
    "median_absolute_deviation",
    "mode",
    "spread",
    "variance",
    "midrange",
    "stdev",
    "coefficient_of_variation",
    "sum_of_squares",
    "harmonic_mean",
    "geometric_mean",
    "trimmed_mean",
    "count_above",
    "percentile",
    "describe",
    "root_mean_square",
    "contraharmonic_mean",
    "lehmer_mean",
    "cubic_mean",
    "mean_of_squares",
    "quartic_mean",
    "power_mean",
    "mean_of_cubes",
    "mean_of_fourth_powers",
    "mean_of_fifth_powers",
    "mean_of_sixth_powers",
    "mean_of_eighth_powers",
    "sum_of_fourth_powers",
    "sum_of_cubes",
    "mean_of_seventh_powers",
]


def mean(values):
    total = 0
    count = 0
    for v in values:
        total += v
        count += 1
    if count == 0:
        raise ValueError("mean() arg is an empty sequence")
    return total / count


def median(values):
    if not values:
        raise ValueError("median() arg is an empty sequence")
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def median_absolute_deviation(values):
    """Return the median of the absolute differences from the median."""
    values = list(values)
    if not values:
        raise ValueError("median_absolute_deviation() arg is an empty sequence")
    if any(isinstance(v, str) for v in values):
        raise TypeError("median_absolute_deviation() does not accept strings")
    m = median(values)
    return median([abs(v - m) for v in values])


def mode(values):
    """Return the most common value; on a tie, return the smallest of them."""
    if not values:
        raise ValueError("mode() arg is an empty sequence")
    counts = Counter(values)
    best = max(counts.values())
    return min(v for v, c in counts.items() if c == best)


def spread(values):
    """Return the largest value minus the smallest."""
    if not values:
        raise ValueError("spread() arg is an empty sequence")
    return max(values) - min(values)


def variance(values):
    """Return the population variance: the mean of squared differences from the mean."""
    if not values:
        raise ValueError("variance() arg is an empty sequence")
    m = mean(values)
    return sum((v - m) ** 2 for v in values) / len(values)


def midrange(values):
    """Return the mean of the smallest and largest value."""
    if not values:
        raise ValueError("midrange() arg is an empty sequence")
    return (min(values) + max(values)) / 2


def stdev(values):
    """Return the population standard deviation: the square root of the variance."""
    if not values:
        raise ValueError("stdev() arg is an empty sequence")
    return math.sqrt(variance(values))


def coefficient_of_variation(values):
    """Return the population standard deviation divided by the mean."""
    values = list(values)
    if not values:
        raise ValueError("coefficient_of_variation() arg is an empty sequence")
    m = mean(values)
    if m == 0:
        raise ValueError("coefficient_of_variation() mean is 0")
    return stdev(values) / m


def sum_of_squares(values):
    """Return the sum of each value squared."""
    if not values:
        raise ValueError("sum_of_squares() arg is an empty sequence")
    return sum(v ** 2 for v in values)


def harmonic_mean(values):
    """Return the number of values divided by the sum of their reciprocals."""
    if not values:
        raise ValueError("harmonic_mean() arg is an empty sequence")
    if any(v <= 0 for v in values):
        raise ValueError("harmonic_mean() requires positive values")
    return len(values) / sum(1 / v for v in values)


def geometric_mean(values):
    """Return the n-th root of the product of the values; all must be positive."""
    if not values:
        raise ValueError("geometric_mean() arg is an empty sequence")
    if any(v <= 0 for v in values):
        raise ValueError("geometric_mean() requires positive values")
    return math.exp(sum(math.log(v) for v in values) / len(values))


def trimmed_mean(values, k):
    """Return the mean once the k smallest and k largest values are left out."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("trimmed_mean() k must be a whole number, 0 or more")
    ordered = sorted(values)
    if not ordered:
        raise ValueError("trimmed_mean() arg is an empty sequence")
    if len(ordered) <= 2 * k:
        raise ValueError("trimmed_mean() would leave no values")
    return mean(ordered[k:len(ordered) - k])


def count_above(values, threshold):
    """Return how many values are strictly greater than threshold."""
    return sum(1 for v in values if v > threshold)


def percentile(values, q):
    """Return the q-th percentile (q from 0 to 100) by linear interpolation between closest ranks."""
    if not 0 <= q <= 100:
        raise ValueError("percentile() q must be between 0 and 100")
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile() arg is an empty sequence")
    rank = (len(ordered) - 1) * q / 100
    lo = math.floor(rank)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)


def describe(values):
    """Return a dict with count, mean, median, stdev (population) and p90 of the values."""
    ordered = list(values)
    if not ordered:
        raise ValueError("describe() arg is an empty sequence")
    return {
        "count": len(ordered),
        "mean": mean(ordered),
        "median": median(ordered),
        "stdev": stdev(ordered),
        "p90": percentile(ordered, 90),
    }


def root_mean_square(values):
    """Return the square root of the mean of the squares of the values."""
    values = list(values)
    if not values:
        raise ValueError("root_mean_square() needs at least one value")
    return math.sqrt(sum(v ** 2 for v in values) / len(values))


def contraharmonic_mean(values):
    """Return the sum of the squares divided by the sum of the values."""
    if not values:
        raise ValueError("contraharmonic_mean() needs at least one value")
    return sum(v ** 2 for v in values) / sum(values)


def lehmer_mean(values, p):
    """Return the sum of v ** p divided by the sum of v ** (p - 1)."""
    if not values:
        raise ValueError("lehmer_mean() needs at least one value")
    return sum(v ** p for v in values) / sum(v ** (p - 1) for v in values)


def cubic_mean(values):
    """Return the cube root of the mean of the cubes."""
    values = list(values)
    if not values:
        raise ValueError("cubic_mean() needs at least one value")
    m = sum(v ** 3 for v in values) / len(values)
    return math.copysign(abs(m) ** (1 / 3), m)


def mean_of_squares(values):
    """Return the mean of the squares of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_squares(): no values")
    return sum(v ** 2 for v in values) / len(values)


def quartic_mean(values):
    """Return the fourth root of the mean of the fourth powers."""
    values = list(values)
    if not values:
        raise ValueError("quartic_mean(): no values")
    return (sum(v ** 4 for v in values) / len(values)) ** 0.25


def power_mean(values, p):
    """Return the p-th root of the mean of v ** p."""
    values = list(values)
    if not values:
        raise ValueError("power_mean(): no values")
    if p == 0:
        raise ValueError("power_mean(): p must not be 0")
    return (sum(v ** p for v in values) / len(values)) ** (1 / p)


def mean_of_cubes(values):
    """Return the mean of the cubes of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_cubes(): empty")
    return sum(v ** 3 for v in values) / len(values)


def mean_of_fourth_powers(values):
    """Return the mean of the fourth powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_fourth_powers(): empty")
    return sum(v ** 4 for v in values) / len(values)


def mean_of_fifth_powers(values):
    """Return the mean of the fifth powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_fifth_powers(): empty")
    return sum(v ** 5 for v in values) / len(values)


def mean_of_sixth_powers(values):
    """Return the mean of the sixth powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_sixth_powers(): empty")
    return sum(v ** 6 for v in values) / len(values)


def mean_of_eighth_powers(values):
    """Return the mean of the eighth powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_eighth_powers(): empty")
    return sum(v ** 8 for v in values) / len(values)


def sum_of_fourth_powers(values):
    """Return the sum of the fourth powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("sum_of_fourth_powers(): empty")
    return sum(v ** 4 for v in values)


def sum_of_cubes(values):
    """Return the sum of the cubes of the values."""
    values = list(values)
    if not values:
        raise ValueError("sum_of_cubes(): empty")
    if any(isinstance(v, bool) for v in values):
        raise TypeError("sum_of_cubes(): bool not allowed")
    return sum(v ** 3 for v in values)


def mean_of_seventh_powers(values):
    """Return the mean of the seventh powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_seventh_powers(): empty")
    return sum(v ** 7 for v in values) / len(values)
