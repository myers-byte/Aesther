"""Physical noise from this computer's processor, tested as NIST SP 800-90B describes.

How long a memory access and a few instructions take varies with electrical noise, interrupts
and cache state. The result is mixed into the kernel's generator, which feeds every guest's
virtual random-number device. It is added without claiming credit, so a bad source cannot
weaken anything. Only an accredited laboratory can certify an entropy source; none has seen this one.
"""

import hashlib
import itertools
import math
import time

FALSE_ALARM = 2.0**-20


def proportion_cutoff(min_entropy, window=512):
    p = 2.0**-min_entropy
    if p >= 1:
        return window + 1
    term, tail = window * math.log(p), 0.0
    for matches in range(window, 0, -1):
        tail += math.exp(term)
        if tail > FALSE_ALARM:
            return matches + 1
        term += math.log(matches / (window - matches + 1)) + math.log1p(-p) - math.log(p)
    return 1


def health(samples, min_entropy, window=512):
    """Run both continuous tests of section 4.4. Returns what failed, or None."""
    repeat_limit = 1 + math.ceil(20 / min_entropy)
    share_limit = proportion_cutoff(min_entropy, window)
    last, run = None, 0
    for sample in samples:
        run = run + 1 if sample == last else 1
        last = sample
        if run >= repeat_limit:
            return f"the same value {run} times"
    for begin in range(0, len(samples) - window + 1, window):
        block = samples[begin : begin + window]
        if block.count(block[0]) >= share_limit:
            return f"one value fills {block.count(block[0])} of {window} samples"
    return None


def _upper(p, count):
    return min(1.0, p + 2.576 * math.sqrt(p * (1 - p) / (count - 1)))


def estimate(samples, lags=16):
    """The lowest of three estimates, in bits per sample."""
    count = len(samples)
    if count < 1024:
        raise ValueError("at least 1024 samples are needed")
    counts = {}
    for sample in samples:
        counts[sample] = counts.get(sample, 0) + 1
    common = -math.log2(_upper(max(counts.values()) / count, count))
    guess = max(
        _upper(sum(a == b for a, b in zip(samples, samples[lag:], strict=False)) / (count - lag), count - lag)
        for lag in range(1, lags + 1)
    )
    pairs = {(a, b): 0 for a in (0, 1) for b in (0, 1)}
    bits = [sample & 1 for sample in samples]
    for pair in itertools.pairwise(bits):
        pairs[pair] += 1
    alternating = math.sqrt(
        pairs[0, 1] / max(1, pairs[0, 0] + pairs[0, 1]) * pairs[1, 0] / max(1, pairs[1, 0] + pairs[1, 1])
    )
    steady = max(pairs[a, a] / max(1, pairs[a, 0] + pairs[a, 1]) for a in (0, 1))
    low_bit = -math.log2(max(steady, alternating))
    return max(0.0, min(common, -math.log2(max(guess, 2**-8)), 8 * low_bit))


def jitter(count=20000):
    """Collect timing noise as the low byte of each delay in the clock's own steps."""
    memory, clock, samples, at = bytearray(1 << 20), time.perf_counter_ns, [], 0
    before = clock()
    for _ in range(count):
        for _ in range(8):
            # A plain stride: pseudo-random addresses would make the timing look noisier than it is.
            at = at + 4159 & 0xFFFFF
            memory[at] = memory[at] + 1 & 0xFF
        now = clock()
        samples.append(now - before)
        before = now
    step = math.gcd(*samples) or 1
    return [sample // step & 0xFF for sample in samples]


def gather(mix=True):
    """Measure the source and, if it is healthy, stir 32 bytes of it into the kernel's generator."""
    samples = jitter()
    measured = estimate(samples)
    result = {"samples": len(samples), "bits_per_sample": round(measured, 3), "certified": False, "mixed_in": False}
    claimed = measured / 2  # nobody has checked the estimate, so use half of it
    if claimed < 0.02:
        return {**result, "healthy": False, "problem": "the timing is too regular"}
    problem = health(samples, claimed)
    if problem or claimed * len(samples) < 512:
        return {**result, "healthy": False, "problem": problem or "too little noise"}
    if mix:
        seed = hashlib.sha256(b"AETHER jitter v1" + bytes(samples)).digest()
        try:
            with open("/dev/random", "wb", buffering=0) as pool:  # any user may add; it earns no credit
                pool.write(seed)
            result["mixed_in"] = True
        except OSError:
            pass  # Android does not let apps add to the pool
    return {**result, "healthy": True, "problem": None}
