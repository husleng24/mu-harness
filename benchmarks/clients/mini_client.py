"""Stage the official mini CLI in an x86_64 Debian CPython 3.13 guest.

Run this file with a private wheel cache path to populate it from PyPI.
Only the import closure of the configured CLI is needed. Loading the image
does not run installers or fetch optional dataset, UI or provider backends.
"""
import hashlib
import io
from pathlib import Path
import re
import sys
import zipfile

# files.pythonhosted.org/packages path, byte count, SHA-256.
WHEELS = """\
ab/72/fa2931439aa31c7620a6fd068089a94c0bf7db7a7baaeb0d4c8366454666/mini_swe_agent-3.1.0-py3-none-any.whl 123124 03f6487942e8343e58db8d90684b78ce486aed35230a6b6113ef8d798f3d85d6
5e/b1/9530d6bee606979d54501adcc767d958a38929827f11a524b0d93429d2ad/annotated_doc-0.0.7-py3-none-any.whl 5286 6bc31bbbec6dfaaedc1676dbc11dbda96fe22a2b5c400e9ebad113fec44a9dc6
55/0d/2169574afa94e34f477ceba1e739ae508ddc920b8a54c9e8fa6427054fda/annotated_types-0.9.0-py3-none-any.whl 13501 aaec44242fa1ca64010f6ee8b9f5c19108ad9d0ffed1bdf51a6676c639261ed0
6d/39/5eec3296860b94ac20bb8ed807725b88f6adfab3f343df592afd975f5f86/certifi-2026.11.20-py3-none-any.whl 127913 7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f
d2/0d/07ab8eb9b7015274353eac2add4067bde1ab1b51912bbae505392905eedd/charset_normalizer-3.5.3-py3-none-any.whl 68878 96e268b0cbda016ac519513294fcd17032264085b600abaac58b93049477e132
30/a7/caf58945e4b58d65a2e1600a58874c054186ed409c4ea39de423a0862dcb/idna-3.22-py3-none-any.whl 70668 31a31af1332d71003834bba75d6ace36b5c68932a27e803d745d3fb0e78988e4
62/a1/3d680cbfd5f4b8f15abc1d571870c5fc3e594bb582bc3b64ea099db13e56/jinja2-3.1.6-py3-none-any.whl 134899 85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67
18/9e/fe8e0e95757f448e97099819bdfcd0efeea28b85abb4944c13fa9165fe16/markdown_it_py-4.4.0-py3-none-any.whl 100181 54aabf22be5c222fb6267aa11bed4c616658c7cee1ba0dc9bd87a1e3258395ad
63/e0/cec6865dfe88cb48fedd4b20aed6af5158e41092adcbf3e028bcc6ec2108/markupsafe-3.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl 23017 434139499bb20b502ed3baa1f169e618f924a97e7a777fea1a49446d80106cf6
b3/38/89ba8ad64ae25be8de66a6d463314cf1eb366222074cfda9ee839c56a4b4/mdurl-0.1.2-py3-none-any.whl 9979 84008a41e51615a49fc9966191ff91509e3c40b939176e643fd50a5c2196b8f8
f3/6a/0fa5bfa0587d7d9285b6d07bfbd1b27bd73cfd934119bd58998e77550c4d/platformdirs-4.16.0-py3-none-any.whl 95660 b1e850499b77dd0c1d949a34c72f54efa964c59e66eb94bcc9ea05ceeb33dc18
54/6f/84908cad2d6aa5144abcf7b42709fe4fdb459bc640ec7ac5786e7693dabc/prompt_toolkit-3.0.53-py3-none-any.whl 392288 01c0891d7f9237d5e339f7d3e42cdae80b7534abb1c7c0e3352efba6231492f2
8a/8c/824a686c4ba815ddb0722f9e66272088bccd4e1ae1d2f7015375e4a4fc7f/pydantic-2.14.4-py3-none-any.whl 494865 653a2ad9f6d8858529c77c72717d0ea991d6c6837fe683246b2f4b2bbfc3fadc
13/c2/62015187d0e986dafc530ea4df390fce3d3379c744959148806668d40ab9/pydantic_core-2.50.5-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl 2264332 cbfde3ad127786f1dea1a6cd89a5eb824a16203f24743ad2b4e07506f43bc844
1e/69/7571ad1e4f4bc84a53d917d18e4cf0b75c2c71b2ee5baeb44637a91c47f6/pygments-2.21.1-py3-none-any.whl 1256096 25abec17e464ad42ce80606a0f2f9d9097c59868e168ec41f28620c1d74f15e6
d8/a4/fcf237989bf55cbec89815d0520bc804748ff216537b905b8bc1efa902b6/python_dotenv-1.2.5-py3-none-any.whl 25450 073c49d7fb901a4825ab4a42bb8c4b18e1a13b7b920344888a6f40dc1f9ae300
6d/02/123fb71a562339d0d384f474ebd0020cf4abb4520716ba5e68b52aa69a43/pyyaml-6.0.5-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl 839453 7ff4001d34d9ff63ad938638843db68848258d6c7f5d3590b2fd95ace847002e
a0/f4/c67b0b3f1b9245e8d266f0f112c500d50e5b4e83cb6f3b71b6528104182a/requests-2.34.2-py3-none-any.whl 73075 2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0
82/3b/64d4899d73f91ba49a8c18a8ff3f0ea8f1c1d75481760df8c68ef5235bf5/rich-15.0.0-py3-none-any.whl 310654 33bd4ef74232fb73fe9279a257718407f169c09b78a87ad3d296f548e27de0bb
e0/f9/0595336914c5619e5f28a1fb793285925a8cd4b432c9da0a987836c7f822/shellingham-1.5.4-py2.py3-none-any.whl 9755 7ecfff8f2fd72616f7481040475a65b2bf8af90a56c89140852d1120324e8686
d6/26/1ff2b0721ac66a3ec5b1402b333110b352ab0a8724052ac279a7b82d40c4/tenacity-9.2.1-py3-none-any.whl 32310 9e56f17539296baab7beabb08b92f6ee3d7be92d8be72d763360677c2ad6580e
6a/74/6b3b3586ebfc4a28faedf7ee8ca1c267913f51a9d781b712443b790f63b4/typer-0.33.0-py3-none-any.whl 125766 d4c1e13f5b76f7f97fd678f7da7fcefa7ec7c30a11e81715b33fbed97491e691
49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl 45571 481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
de/0c/ea2544850a7c135e15033a5c7a8e7211136184b7ae63e2239d557c2b3019/typing_inspection-0.4.5-py3-none-any.whl 14874 bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39
2a/6c/4df62db7d535c9b55abf7dfc92f86f15234eb82f7f45ce9ffc2be9f70743/urllib3-2.8.1-py3-none-any.whl 137362 12e17a1ecf5a4b92c85b50e43c624b039033bf0ffadb98f77cd8e53fa57b0435
d0/fa/11b9b721d6e4026b4552b5f344e1c115b08684bfb42824d790c060434799/wcwidth-0.9.6-py3-none-any.whl 329650 a1e564ff7fc57c735e8d798048c2be7ccad6f6e8caa5e2e44979ec56b98aa85c
"""


def _wheels(cache, download=False):
    for row in WHEELS.splitlines():
        source, count, pin = row.split()
        path = Path(cache)/Path(source).name
        fetch = download and not path.exists()
        if fetch:
            from urllib.request import urlopen
            with urlopen('https://files.pythonhosted.org/packages/'+source, timeout=60) as response:
                raw = response.read(int(count)+1)
        else:
            if path.is_symlink() or not path.is_file():
                raise ValueError(f'unavailable mini wheel: {path.name}')
            with path.open('rb') as file:
                raw = file.read(int(count)+1)
        if len(raw) != int(count) or hashlib.sha256(raw).hexdigest() != pin:
            raise ValueError(f'invalid mini wheel: {path.name}')
        if fetch:
            with path.open('xb') as file:
                file.write(raw)
        yield raw


def install(cache):
    """Return absolute guest paths for a fresh image, after checking every wheel."""
    gateway = Path(__file__).with_name('mini_gateway.py')
    files = {'/mini/mini_gateway.py': (0o100444, gateway.read_bytes())}
    for raw in _wheels(cache):
        with zipfile.ZipFile(io.BytesIO(raw)) as wheel:
            for name in wheel.namelist():
                if name.endswith('/'):
                    continue
                path = '/mini/'+name
                if path in files or set(name.split('/')) & {'', '.', '..'}:
                    raise ValueError('ambiguous mini entry')
                files[path] = (0o100444, wheel.read(name))
    return files


def command(home, url, task, tokens, requests=70, *, shell_fd):
    """Launch in a fresh guest. Pass only shell_fd and keep the trajectory private."""
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9]\d{0,4})/v1/chat/completions', url, re.ASCII)
    home = Path(home)
    if isinstance(task, bytes):
        task = task.decode()
    if not (match and int(match[1]) <= 65535 and home.is_absolute()
            and type(task) is str and task and '\0' not in task
            and type(tokens) is int and 1 <= tokens <= 65536
            and type(requests) is int and 1 <= requests <= 70
            and type(shell_fd) is int and shell_fd >= 3):
        raise ValueError('invalid mini parameters')
    # mini reads .env on import. Do not let another task supply settings.
    home.mkdir(mode=0o700, exist_ok=True)
    if home.resolve(strict=True) != home or any(home.iterdir()) or home.stat().st_mode & 0o077:
        raise ValueError('unsafe mini home')
    env = dict(HOME=str(home), PATH='/usr/bin:/bin', LC_ALL='C.UTF-8',
               MSWEA_GLOBAL_CONFIG_DIR=str(home), MSWEA_CONFIGURED='1', MSWEA_SILENT_STARTUP='1',
               MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT='1', MU_SHELL_FD=str(shell_fd), MU_MODEL_PORT=match[1])
    argv = ['/usr/bin/python3', '-IBS', '-c',
            "import sys; sys.path.insert(0, '/mini'); import mini_gateway; mini_gateway.main()",
            '--model-class', 'mini_gateway.Chat', '--environment-class', 'mini_gateway.Shell',
            '--model', 'deepseek-flash', '--yolo', '--exit-immediately',
            '-c', '/mini/minisweagent/config/mini.yaml', '-c', f'agent.step_limit={requests}',
            '-c', f'model.model_kwargs.max_tokens={tokens}', '-c', 'model.context_window=1048576',
            '-c', 'model.cost_tracking=ignore_errors', '--task', task]
    return env, argv


if __name__ == '__main__':
    cache = Path(sys.argv[1])
    cache.mkdir(mode=0o700, exist_ok=True)
    print('Verified wheels:', sum(1 for _ in _wheels(cache, download=True)))
