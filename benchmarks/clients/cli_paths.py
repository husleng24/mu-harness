"""Literal targets shared by external CLI approval and the disconnected client guest."""


def literal(path):
    return (type(path) is str and 0 < len(path.encode()) <= 1023 and path.isprintable()
            and '\\' not in path and path == path.strip() and not path.startswith(('~', '@'))
            and not path.lower().startswith('file:')
            and all(part and not part.startswith('.') for part in path.split('/')))


def targets(text):
    """Extract only approved add/update targets. The official tool parses and applies the hunks."""
    rows = text.removesuffix('\n').split('\n')
    if rows[0] != '*** Begin Patch' or rows[-1] != '*** End Patch' or '\r' in text or '\0' in text:
        return []
    paths = {}
    for row in rows[1:-1]:
        if row.startswith(('*** Add File: ', '*** Update File: ')):
            path = row.partition(': ')[2]
            if not literal(path) or path in paths:
                return []
            paths[path] = None
        elif (not paths or (row.lstrip().startswith('***') and row != '*** End of File')
              or not row.startswith(('+', '-', ' ', '@@', '*** End of File'))):
            return []
    return list(paths)
