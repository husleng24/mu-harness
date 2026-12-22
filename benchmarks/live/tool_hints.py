"""Emit local_tools.c for a disposable benchmark build, changing only field descriptions."""
import json
import sys

PATH = 'Use a workspace-relative path like src/main.c. No leading / or empty, . or .. components.'
RANGE = {'offset': 'Zero-based byte offset. Start at 0.',
         'length': 'Bytes to read (1 to 24576). Follow next_offset when more is true.'}
DIRECTORY = "Use '.' for the workspace root or a relative directory like src. No hidden directories."

HINTS = {
    'mu-path': {'write_file': {'path': PATH}},
    'mu-read-path': {'read_file': {'path': PATH}},
    'mu-read-range': {'read_file': RANGE},
    'mu-files': {'read_file': {'path': PATH, **RANGE}, 'write_file': {'path': PATH},
                 'apply_edits': {'path': PATH, 'edits': 'Use unique, disjoint matches in the original text.'}},
    'mu-check': {'bash': {
        'command': 'For checks, test the requested result directly. Report mismatches briefly and exit nonzero.'}},
    # Offline probes only. Always build from the unmodified control.
    'mu-shell': {'bash': {
        'command': 'Use one Bash script. Escape double quotes, backslashes and newlines in JSON.'}},
    'mu-extra': {
        'bash': {'cwd': "Use '.' for the workspace root or a relative directory like src.",
                 'command': 'Pass the script directly, e.g. ls -l. Bash runs with pipefail.'},
        'find_paths': {'directory': DIRECTORY,
                       'pattern': "Use '*' for one level or '**/*.c' for recursive matches. Only * is a wildcard."},
        'search_text': {'directory': DIRECTORY,
                        'query': 'Case-sensitive literal text, not a regex. No line breaks.'}},
}


def render(source, client):
    # These particular C literals are JSON strings. Reject format drift instead
    # of touching other literals or silently emitting a second control binary.
    restore_control = client == 'mu-worker'
    for tool, fields in HINTS['mu-check' if restore_control else client].items():
        marker = 'TEXT("' + tool + '")'
        if source.count(marker) != 1:
            raise ValueError('missing or ambiguous tool ' + tool)
        start = source.index('TEXT("{', source.index(marker)) + len('TEXT(')
        raw, end = json.JSONDecoder().raw_decode(source, start)
        schema = json.loads(raw)
        if json.dumps(raw) != source[start:end] or source[end:end+1] != ')':
            raise ValueError('unexpected schema literal')
        for name, text in fields.items():
            field = schema['properties'][name]
            if restore_control:
                if field.pop('description', None) != text:
                    raise ValueError('unexpected verification hint')
            elif 'description' in field:
                raise ValueError('field already described')
            else:
                field['description'] = text
        replacement = json.dumps(json.dumps(schema, separators=(',', ':')))
        source = source[:start] + replacement + source[end:]
    return source


if __name__ == '__main__':
    sys.stdout.write(render(sys.stdin.read(), sys.argv[1]))
