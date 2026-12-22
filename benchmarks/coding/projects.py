"""Small public Python repair problems, with a separate unseen input set."""
from dataclasses import dataclass
from pathlib import Path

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


CASES += (
    Project("Calendar availability rejects a meeting that touches another meeting without overlapping. "
            "Treat booked intervals as half-open. Reject the proposed interval if it is empty or backwards.",
            "def available(start, end, booked):\n"
            "    if end <= start:\n        return False\n"
            "    return all(end < a or b < start for a, b in booked)\n",
            "def slot_title(start, end):\n    return f'{start}-{end}'\n",
            ((("available(8, 9, [(9, 10)])", True), ("available(12, 13, [(9, 12), (13, 15)])", True)),
             (("available(10, 11, [(9, 10)])", True), ("available(2, 9, [(4, 6)])", False)),
             (("available(1, 4, [(3, 6)])", False), ("available(6, 6, [])", False)),
             (("available(9, 8, [])", False), ("available(2, 6, [(3, 4)])", False))),
            (("src/calendar_slots.py", "end < a or b < start", "end <= a or b <= start"),),
            ("src/calendar_slots.py", "src/calendar_text.py"), 32),
    Project("Returns may temporarily exceed shipments. The inventory balance must never be negative. "
            "An item can ship only with a positive balance that also meets the requested minimum, "
            "even when the minimum is zero.",
            "def balance(shipped, returned):\n    return shipped - returned\n",
            "def can_ship(units, minimum):\n    return units >= minimum\n",
            ((("balance(2, 3)", 0), ("balance(0, 8)", 0)),
             (("can_ship(0, 0)", False), ("can_ship(balance(4, 7), 0)", False)),
             (("can_ship(3, 3)", True), ("can_ship(4, 5)", False)),
             (("balance(7, 2)", 5), ("can_ship(balance(10, 6), 0)", True))),
            (("src/stock_ledger.py", "shipped - returned", "max(0, shipped - returned)"),
             ("src/shipping_rules.py", "units >= minimum", "units > 0 and units >= minimum")),
            ("src/stock_ledger.py", "src/shipping_rules.py"), 32),
    Project("Ticket titles use 'code|description'. The public title must show the text after the first bar, "
            "including any further bars. The internal title must keep showing the code before the first bar. "
            "Without a bar, both show the whole text. Keep trimming surrounding whitespace.",
            "def public_title(text):\n    return text.split('|', 1)[0].strip()\n\n"
            "def internal_title(text):\n    return text.split('|', 1)[0].strip()\n",
            "def ticket_id(key):\n    return str(key)\n",
            ((("public_title('ab| Water ')", "Water"), ("public_title(' a | b|c ')", "b|c")),
             (("internal_title('ab| Water ')", "ab"), ("internal_title(' a | b|c ')", "a")),
             (("public_title(' alone ')", "alone"), ("public_title('ab|')", "")),
             (("internal_title(' alone ')", "alone"), ("public_title('|  ok  ')", "ok"))),
            (("src/ticket_titles.py", "def public_title(text):\n    return text.split('|', 1)[0]",
              "def public_title(text):\n    return text.split('|', 1)[-1]"),),
            ("src/ticket_titles.py", "src/ticket_keys.py"), 152),
    Project("The preference history list is stored oldest first. A lookup should return the most recent "
            "value for the requested key even when that value is false, zero or None. "
            "Use the fallback only when the key has never been stored. Do not modify the list.",
            "def lookup(history, key, fallback):\n"
            "    for name, value in history:\n        if key == name:\n            return value\n"
            "    return fallback\n",
            "def describe_key(name):\n    return name.replace('_', ' ')\n",
            ((("lookup([('x',1),('x',0)], 'x', 9)", 0), ("lookup([('k',2),('k',None),('z',4)], 'k', 7)", None)),
             (("lookup([], 'key', 5)", 5), ("lookup([('y',1)], 'x', 3)", 3)),
             (("lookup([('a',True),('a',False)], 'a', True)", False),
              ("lookup([('a',2),('b',7),('a',8)], 'a', 5)", 8)),
             (("lookup([('a',2),('b',7)], 'a', 5)", 2),
              ("(lambda h: (lookup(h,'a',9), h))([('a',1),('a',2)])", (2,[('a',1),('a',2)])))),
            (("src/settings_history.py", "in history:", "in reversed(history):"),),
            ("src/settings_history.py", "src/settings_text.py"), 152),
)


@dataclass(frozen=True)
class HiddenPaths(Project):
    def checker(self, hidden=False):
        # The public check names the APIs but discovers modules dynamically.
        # Only the independent process receives the additional test inputs.
        _, calls = super().checker(hidden).split("globals().update(", 1)
        code = ("import runpy\nfrom pathlib import Path\napi = {}\n"
                "for path in sorted(Path('src').glob('*.py')):\n"
                "    api.update(runpy.run_path(str(path)))\n"
                "globals().update(" + calls)
        if any(p in code or Path(p).name in code for p in self.paths):
            raise ValueError("source path disclosed")
        return code


CASES += (
    HiddenPaths("A voucher remains valid throughout its expiry day. It must still be rejected after that "
                "day and while suspended. Preserve all other conditions.",
                "def redeemable(today, expiry, suspended):\n    return not suspended and today < expiry\n",
                "def voucher_title(name):\n    return name.strip()\n",
                ((("redeemable(9, 9, False)", True), ("redeemable(18, 18, False)", True)),
                 (("redeemable(10, 9, False)", False), ("redeemable(21, 10, False)", False)),
                 (("redeemable(4, 9, True)", False), ("redeemable(7, 7, True)", False)),
                 (("redeemable(4, 9, False)", True), ("redeemable(5, 6, False)", True))),
                (("src/voucher_expiry.py", "today < expiry", "today <= expiry"),),
                ("src/voucher_expiry.py", "src/voucher_text.py"), 32),
    HiddenPaths("The invoice total for a parcel must be its weight multiplied by the unit rate. "
                "The outstanding amount is the unpaid part of that total. Overpayment must leave zero outstanding.",
                "def parcel_total(weight, rate):\n    return weight + rate\n",
                "def outstanding(total, paid):\n    return max(0, paid - total)\n",
                ((("parcel_total(3, 7)", 21), ("parcel_total(10, 12)", 120)),
                 (("parcel_total(0, 4)", 0), ("parcel_total(7, 0)", 0)),
                 (("outstanding(11, 3)", 8), ("outstanding(parcel_total(8, 5), 2)", 38)),
                 (("outstanding(4, 9)", 0), ("outstanding(11, 11)", 0))),
                (("src/rated_items.py", "weight + rate", "weight * rate"),
                 ("src/collections_due.py", "paid - total", "total - paid")),
                ("src/rated_items.py", "src/collections_due.py"), 32),
    HiddenPaths("A playlist must remove duplicate track names while keeping the order of first appearance. "
                "The alphabetical index must still return a sorted list of distinct tracks.",
                "def playlist(tracks):\n    return sorted(set(tracks))\n\n"
                "def alphabetical(tracks):\n    return sorted(set(tracks))\n",
                "def track_count(names):\n    return len(names)\n",
                ((("playlist(['B','A','B'])", ['B', 'A']), ("playlist(['z','b','a','b','z'])", ['z', 'b', 'a'])),
                 (("playlist(['a','a'])", ['a']), ("playlist([])", [])),
                 (("alphabetical(['B','A','B'])", ['A', 'B']), ("alphabetical(['z','a','z'])", ['a', 'z']))),
                (("src/playlist_order.py", "def playlist(tracks):\n    return sorted(set(tracks))",
                  "def playlist(tracks):\n    return list(dict.fromkeys(tracks))"),),
                ("src/playlist_order.py", "src/playlist_display.py"), 152),
    HiddenPaths("Warehouse bin identifiers are case-sensitive. Trim surrounding spaces but preserve the identifier's "
                "case. Description matching must keep trimming and ignoring case.",
                "def bin_key(text):\n    return text.strip().lower()\n",
                "def description_key(text):\n    return text.strip().lower()\n",
                ((("bin_key(' A07 ')", "A07"), ("bin_key(' qQ2 ')", "qQ2")),
                 (("bin_key('  ab ')", "ab"), ("bin_key(' X b ')", "X b")),
                 (("description_key(' MID ')", "mid"), ("description_key(' Rack 2 ')", "rack 2"))),
                (("src/unit_index.py", "text.strip().lower()", "text.strip()"),),
                ("src/unit_index.py", "src/text_helpers.py"), 152),
)
