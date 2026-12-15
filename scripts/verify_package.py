"""Exercise the built portable artifact in a fresh directory, including diagnostics."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcforge import __version__
from mcforge.product import documented_files


def main():
    package = ROOT / 'dist' / f'Minecraft-Forge-{__version__}.zip'
    scratch = ROOT / 'local'
    scratch.mkdir(exist_ok=True)
    with zipfile.ZipFile(package) as archive, tempfile.TemporaryDirectory(dir=scratch) as directory:
        assert archive.testzip() is None, 'ZIP CRC failure'
        checksum_file = package.with_suffix('.zip.sha256').read_bytes()
        assert b'\r' not in checksum_file, 'checksum file must use LF line endings'
        assert checksum_file.split()[0].decode() == hashlib.sha256(package.read_bytes()).hexdigest(), 'checksum file does not match the ZIP'
        manifest = json.loads(archive.read('PACKAGE-MANIFEST.json'))
        assert set(manifest['files']) == set(archive.namelist()) - {'PACKAGE-MANIFEST.json'}
        # Every toolkit file the agent docs name (the MCP bridge, CLAUDE.md, the skill, scripts) is in the archive.
        absent = sorted(set(documented_files(ROOT)) - set(archive.namelist()))
        assert not absent, f'documented files missing from the archive: {absent}'
        for name in ('forge_mcp.py', 'CLAUDE.md', 'AGENTS.md', 'skills/minecraft-forge/SKILL.md'):
            assert name in archive.namelist(), name
        for name, checksum in manifest['files'].items():
            assert not name.startswith(('/', '../', 'local/', 'dist/')) and '..' not in Path(name).parts
            assert hashlib.sha256(archive.read(name)).hexdigest() == checksum, name
        archive.extractall(directory)
        for command in (['--version'], ['doctor'], ['self-test'], ['init', 'probe', '--mod-id', 'zipprobe', '--package', 'dev.mcforge.zipprobe', '--name', 'ZIP Probe', '--with-tests'], ['doctor', '--project', 'probe']):
            subprocess.run([sys.executable, '-m', 'mcforge', *command], cwd=directory, check=True)
    print('Portable artifact checks passed')


if __name__ == '__main__':
    main()
