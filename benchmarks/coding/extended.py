"""Additional behavior checks after the original score is frozen. Never shown to the agent."""

# These programs run only in the independent read-only verifier.
LOAD = """
from runpy import run_path
code = run_path('src/core.py')
display = run_path('src/format.py')
def expect(actual, expected):
    if actual != expected:
        raise SystemExit(1)
"""

CHECKS = (
    """
for limit in range(10):
    for used in range(limit + 1):
        for amount in range(-2, 13):
            expect(code['allowed'](used, amount, limit), 0 <= amount <= limit - used)
""",
    """
for seconds in [*range(185), 3599, 3600, 3601, 6000, 6001, 86400]:
    minutes, left = divmod(seconds, 60)
    expect(code['minutes'](seconds), minutes)
    expect(display['label'](minutes, seconds), str(minutes) + ':' + str(left).zfill(2))
""",
    """
for before in range(5):
    for incoming in range(5):
        old, new = (before, 'z'), (incoming, 'a')
        expect(code['export'](old, new), old if before >= incoming else new)
        expect(code['preview'](old, new), old if before > incoming else new)
""",
    """
expect(display['label'](None), 'unset')
for value in [-2, 0, 0.0, 0.5, 1, 9, 1024]:
    expect(display['label'](value), str(value) + 's')
""",
    """
for size in [1, 2, 3, 7, 8, 16, 31, 257]:
    for length in [*range(100), size - 1, size, size + 1, 2**53 + 1, 10**60 + 3]:
        full, remainder = divmod(length, size)
        expect(code['chunks'](length, size), full + int(remainder != 0))
""",
    r"""
for name in ['', 'a', 'Z', 'A b', 'A  b', 'ŽoË', 'Qwerty12', 'LongerName']:
    for padding in ['', ' ', '\t', '\n  ']:
        expect(code['clean'](padding + name + padding), name)
    expect(display['column'](name), ' ' * max(0, 8 - len(name)) + name)
""",
    """
for n in range(-12, 13):
    expect(display['warning'](n), '' if n <= 0 else str(n))
    expect(display['summary'](n), '' if n < 0 else str(n))
""",
    """
for cents in [*range(-100, 101), 2**60 + 3, -(2**60 + 3), 10**80 + 1, -(10**80 + 1)]:
    expect(code['refund'](cents), (-1 if cents < 0 else 1) * (abs(cents) // 2))
""",
)


def program(index):
    return LOAD + CHECKS[index - 1] + "\nprint('checks passed')\n"
