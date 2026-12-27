#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
import argparse, hashlib, re, zipfile
from pathlib import Path
root = Path(__file__).resolve().parent.parent

def build(output):
    output.mkdir(parents=True, exist_ok=True)
    file = output / 'novapsx-runtime.zip'
    with zipfile.ZipFile(file, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        paths = sorted((root/'novapsx').glob('*.py')) + [root/'novapsx/translations/en.json', root/'config/novapsx.json']
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise ValueError(f'Unexpected path: {path.name}')
            archive.write(path, path.relative_to(root).as_posix())
    (output/'novapsx-runtime.zip.sha256').write_text(hashlib.sha256(file.read_bytes()).hexdigest()+'  novapsx-runtime.zip\n')
    return file

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    print(build(parser.parse_args().output))
