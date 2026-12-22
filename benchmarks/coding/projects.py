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
)



@dataclass(frozen=True)
class Project(Bug):
    paths: tuple
    modules: int

    def checker(self, hidden=False):
        return super().checker(hidden).replace(CORE, self.paths[0]).replace(FORMAT, self.paths[1])

    def files(self, fixed=False):
        # Plausible but unrelated helpers share vocabulary with each other.
        groups = ("account", "audit", "booking", "catalog", "channel", "delivery", "event", "fee",
                  "invoice", "member", "notification", "order", "payment", "quote", "receipt")
        names = ("cache", "event", "history", "index", "label", "line", "query", "report", "rule", "view")
        files = {}
        for group in groups[:(self.modules - 2) // len(names)]:
            for name in names:
                key = f"{group}_{name}"
                files[f"src/{key}.py"] = (f"def active_{key}(records):\n"
                                          "    return [r for r in records if r.get('active')]\n\n"
                                          f"def {key}_ids(records):\n"
                                          f"    return [r['id'] for r in active_{key}(records)]\n")
        files.update(dict(zip(self.paths, (self.core, self.display))))
        assert len(files) == self.modules and len(set(self.paths)) == 2
        files.update({"AGENTS.md": RULES, "check.py": self.checker()})
        if fixed:
            for path, old, new in self.fixes:
                assert files[path].count(old) == 1
                files[path] = files[path].replace(old, new)
        return files


NAVIGATION = "Before guessing implementation paths or symbols, use read_file to inspect the project check script named above. Follow its local imports and calls to the implementation. Use the exact names you observe."


@dataclass(frozen=True)
class Guidance(Project):
    indirect: bool
    guided: bool = False

    def files(self, fixed=False):
        files = super().files(fixed)
        if self.indirect:
            files["acceptance.py"] = files["check.py"]
            files["check.py"] = "import runpy\nrunpy.run_path('acceptance.py')\n"
        if self.guided:
            files["AGENTS.md"] += "\n" + NAVIGATION
        return files


CASES += (
    Guidance("A comma-separated tag list can include blank fields and duplicate tags. "
             "Trim each tag, drop blanks, and keep just the first appearance of each tag, "
             "preserving order and case.",
             "def parse_tags(text):\n    return [part.strip() for part in text.split(',')]\n",
             "def show_tag(value):\n    return '#' + value\n",
             ((("parse_tags(' beta, A, beta, , a')", ["beta", "A", "a"]),
               ("parse_tags('c,c,B,b , c, B')", ["c","B","b"])),
              (("parse_tags(' ')", []), ("parse_tags(' ,,, ')", [])),
              (("parse_tags('ok')", ["ok"]), ("parse_tags(' x ,y')", ["x","y"]))),
             (("src/tag_parser.py", "[part.strip() for part in text.split(',')]",
               "list(dict.fromkeys(part.strip() for part in text.split(',') if part.strip()))"),),
             ("src/tag_parser.py", "src/tag_display.py"), 32, False),
    Guidance("Retry scheduling should use an exponential delay of two to the power of the attempt index "
             "in seconds, capped at 60 seconds. Attempt indices are nonnegative integers up to 30. "
             "The scheduled timestamp should be the current timestamp plus that delay.",
             "def delay(attempt):\n    return min(60, 2 * attempt)\n",
             "def schedule(now, seconds):\n    return now - seconds\n",
             ((("delay(3)", 8), ("delay(0)", 1)),
              (("delay(8)", 60), ("delay(6)", 60)),
              (("schedule(100, 4)", 104), ("schedule(9, 2)", 11)),
              (("schedule(100, delay(5))", 132), ("schedule(15, delay(7))", 75))),
             (("src/retry_timing.py", "2 * attempt", "2 ** attempt"),
              ("src/retry_queue.py", "now - seconds", "now + seconds")),
             ("src/retry_timing.py", "src/retry_queue.py"), 32, True),
    Guidance("Building an API route must put exactly one slash at the join, removing extra trailing "
             "slashes from the base and extra leading slashes from the segment. Preserve inner slashes. "
             "Keep the raw route builder unchanged.",
             "def api_route(base, segment):\n    return base + '/' + segment\n\n"
             "def raw_route(base, segment):\n    return base + '/' + segment\n",
             "def display_route(text):\n    return str(text)\n",
             ((("api_route('a/', '/b')", "a/b"), ("api_route('/a/b///', '//c/d')", "/a/b/c/d")),
              (("api_route('root', 'v1')", "root/v1"), ("api_route('/', '/c')", "/c")),
              (("raw_route('a/', '/b')", "a///b"), ("raw_route('v1/', 'x')", "v1//x"))),
             (("src/url_builders.py", "def api_route(base, segment):\n    return base + '/' + segment",
               "def api_route(base, segment):\n    return base.rstrip('/') + '/' + segment.lstrip('/')"),),
             ("src/url_builders.py", "src/url_display.py"), 152, False),
    Guidance("A dashboard should report the lower median of a nonempty list of integer latencies. "
             "For even sample counts use the smaller of the two middle values. "
             "Keep the usual middle value for odd counts and leave the input in its original order.",
             "def median(samples):\n    values = sorted(samples)\n    return values[len(values) // 2]\n",
             "def render_latency(ms):\n    return str(ms) + ' ms'\n",
             ((("median([9,1,8,2])", 2), ("median([200,20])", 20)),
              (("median([4,2,1])", 2), ("median([7])", 7)),
              (("median([1,1,2,2])", 1),
               ("(lambda a: (median(a), a))([4,3,2,1])", (2,[4,3,2,1])))),
             (("src/stats_summary.py", "len(values) // 2", "(len(values) - 1) // 2"),),
             ("src/stats_summary.py", "src/stats_display.py"), 152, True),
)
