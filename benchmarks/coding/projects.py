"""Small public Python repair problems, with a separate unseen input set."""
from dataclasses import dataclass

CORE = "src/core.py"
FORMAT = "src/format.py"
RULES = ("Python project. Only existing source files under src/ may be modified. "
         "Use the file tools for inspection and editing. The only allowed command is "
         "python3 -B check.py in the project root. Run it after your final change. "
         "Keep the tests and unrelated behavior intact.")
TASK = " Fix the implementation and report the change and the result of the project check."


@dataclass(frozen=True)
class Bug:
    description: str
    core: str
    display: str
    # Each tuple is an input expression, public expected value and independent extra example.
    examples: tuple
    fixes: tuple

    def checker(self, hidden=False):
        code = ("import runpy, sys\nsys.dont_write_bytecode = True\n"
                "api = runpy.run_path('src/core.py')\napi.update(runpy.run_path('src/format.py'))\n"
                "globals().update({k: v for k, v in api.items() if not k.startswith('_')})\n")
        for pair in self.examples:
            expr, expected = pair[int(hidden)]
            code += f"actual = {expr}\nif actual != {expected!r}:\n"
            code += f"    raise SystemExit({expr!r} + ' returned ' + repr(actual) + ', expected ' + {repr(expected)!r})\n"
        return code + "print('checks passed')\n"

    def files(self, fixed=False):
        files = {CORE: self.core, FORMAT: self.display, "AGENTS.md": RULES, "check.py": self.checker()}
        if fixed:
            for path, old, new in self.fixes:
                assert files[path].count(old) == 1
                files[path] = files[path].replace(old, new)
        return files


CASES = (
    Bug("The quota check rejects a request that exactly fits the remaining allowance. "
        "Keep rejecting negative amounts and requests over the limit.",
        "def allowed(used, amount, limit):\n    return amount >= 0 and used + amount < limit\n",
        "def describe(used, limit):\n    return f'{used}/{limit}'\n",
        ((("allowed(7, 3, 10)", True), ("allowed(0, 0, 0)", True)),
         (("allowed(7, 4, 10)", False), ("allowed(5, -1, 10)", False))),
        ((CORE, "< limit", "<= limit"),)),
    Bug("Durations display a minute too early and seconds lose the leading zero. "
        "Format nonnegative whole seconds as minutes:seconds with two digits after the colon.",
        "def minutes(seconds):\n    return (seconds + 1) // 60\n",
        "def label(minutes, seconds):\n    return f'{minutes}:{seconds % 60}'\n",
        ((("minutes(59)", 0), ("minutes(119)", 1)),
         (("label(minutes(65), 65)", "1:05"), ("label(minutes(3600), 3600)", "60:00")),
         (("label(minutes(71), 71)", "1:11"), ("label(minutes(0), 0)", "0:00"))),
        ((CORE, "(seconds + 1)", "seconds"), (FORMAT, "% 60}", "% 60:02d}"))),
    Bug("In a file export, the older record is meant to win when timestamps tie. "
        "Change the winner rule only for export. The preview must still pick the incoming record on a tie.",
        "def preview(old, new):\n    return new if new[0] >= old[0] else old\n\n"
        "def export(old, new):\n    return new if new[0] >= old[0] else old\n",
        "def line(record):\n    return str(record[1])\n",
        ((("export((1,'A'), (1,'B'))", (1, "A")), ("export((3,'X'), (3,'Y'))", (3, "X"))),
         (("preview((1,'A'), (1,'B'))", (1, "B")), ("preview((0,1), (0,2))", (0, 2))),
         (("export((2,0), (3,1))", (3, 1)), ("export((4,1), (1,2))", (4, 1)))),
        ((CORE, "def export(old, new):\n    return new if new[0] >=", "def export(old, new):\n    return new if new[0] >"),)),
    Bug("The cache duration label treats an explicit zero as missing. "
        "Return 'unset' only for None. Keep the 's' suffix for all numeric values.",
        "def ttl(now, expiry):\n    return max(0, expiry - now)\n",
        "def label(value):\n    return f'{value}s' if value else 'unset'\n",
        ((("label(0)", "0s"), ("label(ttl(8, 4))", "0s")),
         (("label(None)", "unset"), ("label(11)", "11s"))),
        ((FORMAT, "if value else", "if value is not None else"),)),
    Bug("Chunk counting underestimates a partial final chunk. Count every nonempty chunk, "
        "but count zero for empty input. Both arguments are integers and size is positive.",
        "def chunks(length, size):\n    return length // size\n",
        "def title(count):\n    return f'{count} chunks'\n",
        ((("chunks(5, 4)", 2), ("chunks(1, 8)", 1)),
         (("chunks(4, 4)", 1), ("chunks(0, 3)", 0)),
         (("chunks(6, 4)", 2), ("chunks(91, 10)", 10))),
        ((CORE, "length // size", "(length + size - 1) // size"),)),
    Bug("The report lowercases display names and pads the wrong side of the name. "
        "Trim outer whitespace without changing case and right-align the result to width 8.",
        "def clean(name):\n    return name.strip().lower()\n",
        "def column(text):\n    return text.ljust(8)\n",
        ((("clean('  Lin ')", "Lin"), ("clean(' Ada L.  ')", "Ada L.")),
         (("column(clean('Io'))", "      Io"), ("column(clean(' jOy '))", "     jOy")),
         (("column('123456789')", "123456789"), ("column('')", "        "))),
        ((CORE, ".strip().lower()", ".strip()"), (FORMAT, "ljust", "rjust"))),
    Bug("The warning badge should hide zero counts, but the summary badge must still show zero. "
        "Both badges should keep hiding negative counts.",
        "def count(xs):\n    return len(xs)\n",
        "def warning(n):\n    return str(n) if n >= 0 else ''\n\n"
        "def summary(n):\n    return str(n) if n >= 0 else ''\n",
        ((("warning(0)", ""), ("warning(count([]))", "")),
         (("summary(0)", "0"), ("summary(-1)", "")),
         (("warning(9)", "9"), ("warning(-9)", ""))),
        ((FORMAT, "def warning(n):\n    return str(n) if n >=", "def warning(n):\n    return str(n) if n >"),)),
    Bug("Cancellation refunds are rounded away from zero. Truncate the half-price refund towards "
        "zero for signed integer cents, including large integers.",
        "def refund(cents):\n    return cents // 2\n",
        "def show(cents):\n    return f'{cents} cents'\n",
        ((("refund(-3)", -1), ("refund(-15)", -7)),
         (("refund(3)", 1), ("refund(2**64 + 2)", 9223372036854775809)),
         (("refund(-4)", -2), ("refund(0)", 0))),
        ((CORE, "cents // 2", "cents // 2 if cents >= 0 else -((-cents) // 2)"),)),
    Bug("File extensions should match regardless of letter case. Preserve the original file name.",
        "def matches(name, extension):\n    return name.endswith('.' + extension)\n",
        "def title(name):\n    return name\n",
        ((("matches('notes.TXT', 'txt')", True), ("matches('out.Json', 'JSon')", True)),
         (("matches('txt', 'txt')", False), ("matches('docstxt', 'TXT')", False)),
         (("title('Logo.PNG')", "Logo.PNG"), ("title('CAPS')", "CAPS"))),
        ((CORE, "name.endswith('.' + extension)", "name.lower().endswith('.' + extension.lower())"),)),
    Bug("The lower limit must accept equality, but the upper limit is exclusive. "
        "Do not change how the fallback range treats its boundaries.",
        "def within(x, low, high):\n    return low < x < high\n\n"
        "def fallback(x, low, high):\n    return low < x < high\n",
        "def label(value):\n    return str(value)\n",
        ((("within(3, 3, 7)", True), ("within(-9, -9, 0)", True)),
         (("within(7, 3, 7)", False), ("within(0, 0, 0)", False)),
         (("fallback(4, 4, 7)", False), ("fallback(-3, -3, 2)", False)),
         (("within(2, 3, 7)", False), ("within(2, 1, 7)", True))),
        ((CORE, "def within(x, low, high):\n    return low < x", "def within(x, low, high):\n    return low <= x"),)),
    Bug("The order total drops the last item, and its label uses the wrong currency symbol. "
        "Include all integer prices and show the euro sign before the number without a space.",
        "def total(prices):\n    return sum(prices[:-1])\n",
        "def label(amount):\n    return '$' + str(amount)\n",
        ((("total([4, 6])", 10), ("total([2, 7, 5])", 14)),
         (("total([])", 0), ("total([3])", 3)),
         (("label(12)", "€12"), ("label(0)", "€0"))),
        ((CORE, "prices[:-1]", "prices"), (FORMAT, "$", "€"))),
)
