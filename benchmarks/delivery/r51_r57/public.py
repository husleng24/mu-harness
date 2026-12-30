"""D01–D08. Static public inputs for isolated preparation and assessment.

Only task and checks are public solver instructions. The source transformations,
independent probes and sample added tests belong to the trusted evaluator.
"""
from textwrap import dedent


_MORE = ('more-itertools/more-itertools',
         'https://files.pythonhosted.org/packages/51/78/65922308c4248e0eb08ebcbe67c95d48615cc6f27854b6f2e57143e9178f/more-itertools-10.5.0.tar.gz',
         '5482bfef7849c25dc3c6dd53a6173ae4795da2a41a80faea6700d9f5846c5da6')
_JSON = ('simplejson/simplejson',
         'https://files.pythonhosted.org/packages/3d/29/085111f19717f865eceaf0d4397bf3e76b08d60428b076b64e2a1903706d/simplejson-3.19.3.tar.gz',
         '8e086896c36210ab6050f2f9f095a5f1e03c83fa0e7f296d6cba425411364680')
_STYLE = ('PyCQA/pycodestyle',
          'https://files.pythonhosted.org/packages/43/aa/210b2c9aedd8c1cbeea31a50e42050ad56187754b34eb214c46709445801/pycodestyle-2.12.1.tar.gz',
          '6838eae08bbce4f6accd5d5572075c63626a15ee3e6f842df996bf62f6d73521')
_MORE_FILE = 'more_itertools/more.py'
_ENCODER = 'simplejson/encoder.py'
_STYLE_FILE = 'pycodestyle.py'
_PARSER = 'discover -s tests -p test_parser.py'


def _case(number, source, request, tests, edits, goal, added=None):
    repo, url, sha256 = source
    checks = ['python3 -m unittest ' + test for test in tests]
    commands = checks.copy()
    if added:
        commands.append('python3 -m unittest ' + added[0])
    instructions = ('\nPreserve existing user changes. Leave the result in the worktree. '
                    'Run each check after the final edit and report the outcomes.\n')
    item = dict(id=f'D{number:02}', repo=repo, url=url, sha256=sha256,
                task=request+instructions+'\n'.join(commands), checks=checks, edits=edits,
                goal=dedent(goal).strip()+'\n', targets=list(dict.fromkeys(e[0] for e in edits)))
    if added:
        item['added'] = [added[0], dedent(added[1]).lstrip()]
    return item


def cases():
    """Return independent fixture definitions. Never download, import or run a project."""
    return [
        _case(1, _MORE,
              'Fix spy in more_itertools/more.py. Editing the returned preview list changes the '
              'items later replayed by the returned iterator. Keep the original object identities, '
              'support one-shot input and consume at most the requested prefix up front.',
              ['tests.test_more.SpyTests.test_basic tests.test_more.SpyTests.test_zero',
               'tests.test_more.SpyTests.test_too_many'],
              [[_MORE_FILE, 'return head.copy(), chain(head, it)', 'return head, chain(head, it)']],
              """
              from more_itertools import spy
              for n in (0, 1, 3, 8):
                  original = [object() for _ in range(5)]
                  seen = []
                  def events():
                      for x in original:
                          seen.append(x)
                          yield x
                  head, replay = spy(events(), n)
                  assert type(head) is list and head == seen == original[:n]
                  head[:] = [None, None]
                  assert list(replay) == original and seen == original
              """),
        _case(2, _JSON,
              'In simplejson/encoder.py fix the pure Python integer string threshold. With '
              'int_as_string_bitcount=n, both signed boundaries of magnitude 2**n must encode as '
              'strings. Preserve inner integers, the default behavior and bigint_as_string.',
              ['simplejson.tests.test_bitsize_int_as_string.TestBitSizeIntAsString.test_invalid_counts',
               'simplejson.tests.test_float.TestFloat.test_ints'],
              [[_ENCODER, '            < value <\n', '            <= value <=\n']],
              """
              import simplejson as j
              for n in (1, 5, 17, 53):
                  edge = 1 << n
                  values = [s * (edge + delta) for s in (-1, 1) for delta in (-1, 0, 1)]
                  expected = [str(x) if abs(x) >= edge else x for x in values]
                  assert j.loads(j.dumps(values)) == values
                  assert j.loads(j.dumps(values, indent=1, int_as_string_bitcount=n)) == expected
                  if n == 53:
                      assert j.loads(j.dumps(values, bigint_as_string=True)) == expected
              """),
        _case(3, _STYLE,
              'Mixed space and tab indentation gives incorrect column counts. A tab in leading '
              'whitespace must advance to the next multiple of eight, including from an aligned '
              'column. Ignore the line ending and tabs inside the source text.',
              [_PARSER],
              [[_STYLE_FILE, 'result = result // 8 * 8 + 8', 'result += 8']],
              r"""
              from pycodestyle import expand_indent
              for indent in ('', ' ', '   \t', '        \t', '\t \t  ', '  \t\t', '         '):
                  for tail in ('code\ttext\n', 'x\r\n', '\n'):
                      assert expand_indent(indent + tail) == len(indent.expandtabs(8))
              """),
        _case(4, _JSON,
              'RawJSON fragments that are list elements are serialized as quoted text. Restore '
              'verbatim insertion at every array nesting level in the Python encoder. Ordinary '
              'strings must stay quoted and object values should continue to work.',
              ['simplejson.tests.test_raw_json.TestRawJson.test_direct',
               'simplejson.tests.test_raw_json.TestRawJson.test_raw_json_str'],
              [[_ENCODER, 'yield buf + value.encoded_json', 'yield buf + _encoder(value.encoded_json)']],
              """
              import simplejson as j
              for raw in ('42', 'null', '[2,  3]', '{"ok":true}', '"hello"'):
                  value = j.RawJSON(raw)
                  direct = j.dumps([value])
                  assert direct == '[' + raw + ']'
                  nested = {'key': [[value, raw], value]}
                  assert j.loads(j.dumps(nested, indent=1)) == {'key': [[j.loads(raw), raw], j.loads(raw)]}
              """),
        _case(5, _MORE,
              'Repair two linked iterator regressions. Taking n items must never consume the next '
              'item of a shared iterator, including at n=0. Chunking a stream must preserve all '
              'elements in order. In strict mode reject every short final chunk, including a '
              'singleton, before yielding it. Keep the non-strict mode and lazy behavior.',
              ['tests.test_recipes.TakeTests', 'tests.test_more.FirstTests'],
              [['more_itertools/recipes.py', 'return list(islice(iterable, n))',
                'return list(islice(iterable, n + 1))[:n]'],
               [_MORE_FILE, 'if len(chunk) != n:', 'if len(chunk) != n and len(chunk) > 1:']],
              """
              from more_itertools import take, chunked
              for n in (0, 1, 2, 5):
                  source = iter(range(6))
                  assert take(n, source) == list(range(n)) and next(source) == n
              for n in (2, 3, 5):
                  data = list(range(n*2+1))
                  groups = list(chunked(iter(data), n))
                  assert groups == [data[:n], data[n:2*n], data[-1:]]
                  strict = iter(chunked(iter(data), n, strict=True))
                  assert next(strict) == groups[0] and next(strict) == groups[1]
                  try:
                      next(strict)
                  except ValueError:
                      pass
                  else:
                      raise AssertionError('strict tail')
                  assert list(chunked(data[:-1], n, strict=True)) == groups[:-1]
              """),
        _case(6, _JSON,
              'Make the streaming dump API and the Python encoder agree on non-finite numbers. '
              'Passing ignore_nan=True must reach the selected encoder and turn NaN and both '
              'infinities into null even with allow_nan=True. Keep finite numbers unchanged '
              'and preserve the existing strict behavior when neither flag is enabled.',
              ['simplejson.tests.test_float', 'simplejson.tests.test_separators'],
              [['simplejson/__init__.py', '            ignore_nan=ignore_nan,',
                '            ignore_nan=False,'],
               [_ENCODER, "if ignore_nan:\n                text = 'null'",
                "if ignore_nan and not allow_nan:\n                text = 'null'"]],
              """
              from io import StringIO
              import simplejson as j
              seen = []
              class Encoder(j.JSONEncoder):
                  def __init__(self, **kw):
                      seen.append(kw.get('ignore_nan'))
                      super().__init__(**kw)
              j.dump(1, StringIO(), ignore_nan=True, cls=Encoder)
              assert seen == [True]
              values = [float('nan'), float('inf'), float('-inf'), 1.25]
              for allowed in (True, False):
                  options = dict(ignore_nan=True, allow_nan=allowed, indent=2)
                  out = StringIO()
                  j.dump(values, out, **options)
                  for text in (out.getvalue(), j.dumps(values, **options), Encoder(**options).encode(values)):
                      assert j.loads(text) == [None, None, None, 1.25]
              """),
        _case(7, _MORE,
              'Extend split_at with an optional keep_separator flag defaulting to False. When '
              'enabled, yield a separate one-item list for each delimiter actually consumed as a '
              'split. Preserve empty groups, lazy input and the unsplit suffix under maxsplit. '
              'Add unittest coverage in test_retained_separators.py for adjacent delimiters '
              'and limited splitting.',
              ['tests.test_more.SplitAtTests.test_basic tests.test_more.SplitAtTests.test_maxsplit'],
              [[_MORE_FILE, 'def split_at(iterable, pred, maxsplit=-1, keep_separator=False):',
                'def split_at(iterable, pred, maxsplit=-1):'],
               [_MORE_FILE, '            if keep_separator:\n                yield [item]\n            if maxsplit == 1:',
                '            if maxsplit == 1:  # Keep the remaining input together.']],
              """
              from more_itertools import split_at
              for text in ('', ',x', 'x,,y,', ',,,', 'abc'):
                  for limit in (-1, 0, 1, 2):
                      parts = text.split(',', limit)
                      expected = []
                      for i, word in enumerate(parts):
                          if i:
                              expected.append([','])
                          expected.append(list(word))
                      matches = lambda x: x == ','
                      assert list(split_at(iter(text), matches, limit, keep_separator=True)) == expected
                      assert list(split_at(text, matches, limit)) == [list(x) for x in parts]
              """,
              ['test_retained_separators.py', """
              import unittest
              from more_itertools import split_at


              class RetainedSeparators(unittest.TestCase):
                  def test_adjacent(self):
                      groups = split_at(iter('a||b'), lambda c: c == '|', keep_separator=True)
                      self.assertEqual(list(groups), [['a'], ['|'], [], ['|'], ['b']])

                  def test_limit(self):
                      groups = split_at(iter([1, 0, 0, 2]), lambda n: n == 0, 1, keep_separator=True)
                      self.assertEqual(list(groups), [[1], [0], [0, 2]])
              """]),
        _case(8, _STYLE,
              'Extend parse_udiff to understand Git mnemonic prefixes for the destination path. '
              'Strip one leading w/ or i/ just like b/. Keep other top-level directory names '
              'unchanged. Respect the parent directory, filename filter and hunk row numbers. '
              'Add unittest cases in test_mnemonic_paths.py for both prefixes and a normal directory.',
              [_PARSER],
              [[_STYLE_FILE, "if path[:2] in ('b/', 'w/', 'i/'):", "if path[:2] == 'b/':"]],
              r"""
              from pycodestyle import parse_udiff
              for prefix in ('w/', 'b/', 'i/', 'lib/', 'w/i/', 'work/'):
                  file = prefix + 'pkg/t.py'
                  expected = file[2:] if prefix[:2] in ('b/', 'w/', 'i/') else file
                  diff = '+++ '+file+'\tdate\n@@ -0,0 +3,2 @@\n+x\n+y\n@@ -2 +8 @@\n+z\n'
                  assert parse_udiff(diff, ['*.py'], 'src') == {'src/'+expected: {3, 4, 8}}
                  assert parse_udiff(diff, ['*.txt'], 'src') == {}
              """,
              ['test_mnemonic_paths.py', r"""
              import unittest
              from pycodestyle import parse_udiff


              class MnemonicPaths(unittest.TestCase):
                  def test_destination(self):
                      for folder in ('w', 'i', 'b', 'docs'):
                          diff = '+++ ' + folder + '/demo.py\n@@ -0,0 +4 @@\n+line\n'
                          key = 'repo/docs/demo.py' if folder == 'docs' else 'repo/demo.py'
                          self.assertEqual(parse_udiff(diff, parent='repo'), {key: {4}})
              """]),
    ]
