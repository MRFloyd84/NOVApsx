# Preparing a GitHub repository

This package has not been uploaded to GitHub. Run these commands from the public source folder on your laptop, not from a populated installation directory:

```bash
python3 scripts/check-public-source.py
python3 -m unittest discover -s tests -q
git init -b main
git add .
git diff --cached --stat
git diff --cached
```

Review the staged contents for personal information and third-party assets; the bounded release checker is not a comprehensive secret or license scanner. Configure your own Git identity if needed, then commit:

```bash
git commit -m "Initial public NovaPSX source, version 0.21.14"
```

Create your chosen empty repository on GitHub. Use its actual remote URL; do not add private BIOS, games, user saves or media later. After review, set that remote and push. The GPL license applies to NovaPSX's own work, not to external components. The workflow is prepared; successful local tests do not prove the GitHub Python matrix has run.
