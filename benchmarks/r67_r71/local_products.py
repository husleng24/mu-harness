"""Cache only two measured Linux build products, never a task image or writable workspace."""
import os
from pathlib import Path
import tempfile

from verify_goal import fingerprint, require, sha
from . import cases, cases_registration, local_inputs

FILES = {'mu': 'product_sha256', 'mu-study': 'binary_sha256'}


def _folder(deployment, source):
    fingerprint(source)
    base = deployment.client.parent/'products'
    local_inputs._private(base)
    return base/source


def load(deployment, version):
    """Check the exact pair against the registered build before opening an attempt."""
    folder = _folder(deployment, version['source_sha256'])
    local_inputs._private(folder)
    require({p.name for p in folder.iterdir()} == set(FILES) | {'pins'}, 'unexpected build product inventory')
    pins = cases._read(folder/'pins', cases.SEAL_LIMIT)
    require(pins == dict(local=deployment.binding(), source_sha256=version['source_sha256']),
            'changed build inputs')
    data = {}
    for name, field in FILES.items():
        raw = cases._read_bytes(folder/name, 16*1024**2)
        require(raw.startswith(b'\x7fELF\x02\x01') and sha(raw) == version[field], 'changed Linux product')
        data[name] = raw
    return data


def prepare(deployment, version):
    """One clean build with no task data. Caller holds the desktop lock."""
    from . import local_build
    base = deployment.client.parent/'products'
    base.mkdir(mode=0o700, exist_ok=True)
    source = version['source_sha256']
    folder = _folder(deployment, source)
    if not os.path.lexists(folder):
        require(len(list(base.iterdir())) < 2, 'unexpected build inventory')
        products = local_build.build(deployment, commit=version['commit'])
        require(products.keys() == FILES.keys() and all(sha(products[name]) == version[field]
                for name, field in FILES.items()), 'clean build differs from measured products')
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            for name, data in products.items():
                fd = os.open(Path(tmp)/name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
                with os.fdopen(fd, 'wb') as stream:
                    require(stream.write(data) == len(data), 'partial product write')
                    stream.flush()
                    os.fsync(stream.fileno())
            cases_registration._store(Path(tmp)/'pins', dict(local=deployment.binding(), source_sha256=source))
            os.rename(tmp, folder)
    return load(deployment, version)
