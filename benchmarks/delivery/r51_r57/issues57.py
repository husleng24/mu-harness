"""Public D sources and judge-only repairs. Never import a downloaded tree here."""


def cases():
    repo = 'Python-Markdown/markdown'
    origin = 'https://github.com/' + repo + '/issues/'
    source = 'https://files.pythonhosted.org/packages/'
    header = 'markdown/blockprocessors.py'
    abbr = 'markdown/extensions/abbr.py'
    prelude = """from pathlib import Path
import markdown
assert __debug__ and Path(markdown.__file__).resolve() == Path("markdown/__init__.py").resolve()
"""
    return [
        dict(id='D09', repo=repo, issue=origin+'1606',
             url=source+'2f/15/222b423b0b88689c266d9eac4e61396fe2cc53464459d6a37618ac863b24/markdown-3.8.tar.gz',
             sha256='7df81e63f0df5c4b24b7d156eb81e4690595239b7d70937d0409f1b0de319c6f',
             task=('Python-Markdown #1606. A line of text followed by an underline mixing equals signs '
                   'and hyphens incorrectly becomes a heading. Render such pairs as ordinary paragraph '
                   'text. Keep Setext levels for uniform underlines, including single marks and trailing '
                   'spaces. Preserve ATX headings and horizontal rules.'),
             checks=['python3 -m unittest tests.test_syntax.blocks.test_headers tests.test_syntax.blocks.test_hr'],
             edits=[[header, r'\n[=-]+[ ]*', r'\n(?:=+|-+)[ ]*']],
             targets=[header], goal=prelude+r"""
for underline in ("=-", "-=", "===---", "-=-", "==-=--"):
    text = "Glass\n" + underline
    assert markdown.markdown(text) == "<p>" + text + "</p>"
for underline, level in (("=", 1), ("====  ", 1), ("-", 2), ("----  ", 2)):
    assert markdown.markdown("Harbor\n" + underline) == f"<h{level}>Harbor</h{level}>"
assert markdown.markdown("# Beam\n\n---") == "<h1>Beam</h1>\n<hr />"
"""),
        dict(id='D10', repo=repo, issue=origin+'1512',
             url=source+'54/28/3af612670f82f4c056911fbbbb42760255801b3068c48de792d354ff4472/markdown-3.7.tar.gz',
             sha256='2ae2471477cfd02dbbf038d5d9bc226d40def84b4fe2986e49b59b6b472bbed2',
             task=('Python-Markdown #1512. Enabling the abbreviation extension inserts abbreviation '
                   'markup inside text already protected by another processor. Preserve AtomicString '
                   'element text and tails, including automatic link labels. Continue expanding normal '
                   'occurrences around inline elements, with correct order and titles.'),
             checks=['python3 -m unittest tests.test_syntax.extensions.test_abbr tests.test_syntax.inline.test_autolinks'],
             edits=[[abbr, 'if text := el.text:', 'if (text := el.text) and not isinstance(text, AtomicString):'],
                    [abbr, 'if parent is not None and el.tail:',
                     'if parent is not None and el.tail and not isinstance(el.tail, AtomicString):']],
             targets=[abbr], goal=prelude+r"""
from xml.etree import ElementTree as ET
from markdown.extensions.abbr import AbbrExtension, AbbrTreeprocessor
from markdown.util import AtomicString
link = "https://example.invalid/ARC/"
source = f"ARC <{link}> ARC\n\n*[ARC]: A round curve"
expanded = '<abbr title="A round curve">ARC</abbr>'
assert markdown.markdown(source, extensions=[AbbrExtension()]) == (
    f'<p>{expanded} <a href="{link}">{link}</a> {expanded}</p>')
for which in ('text', 'tail'):
    root = ET.Element('p')
    child = ET.SubElement(root, 'em')
    child.text = child.tail = 'ARC'
    setattr(child, which, AtomicString('ARC'))
    AbbrTreeprocessor(None, {'ARC': 'Arc'}).run(root)
    assert isinstance(getattr(child, which), AtomicString) and getattr(child, which) == 'ARC'
    assert len(list(root.iter('abbr'))) == 1
"""),
    ]
