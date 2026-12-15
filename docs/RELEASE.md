# Release

The one release path of this toolkit. Each step runs on the final tree; an edit after a step starts again at step 1.

1. Gate: `python -m mcforge self-test` (status `passed`) and `python scripts/check_hygiene.py` (exit 0).
2. Version: `__version__` in `mcforge/__init__.py` and the head of `CHANGELOG.md` (`## X.Y.Z - YYYY-MM-DD`, a summary line, then bullets). No other file carries the version; never bump by search and replace (a data key or a test name can hold the same digits).
3. Commit, then build and check the archive:

   ```powershell
   python scripts/package.py
   python scripts/verify_package.py
   ```

   This writes `dist/Minecraft-Forge-X.Y.Z.zip`, `.zip.sha256` and `.zip.receipt.json` (tracked files only, built twice and byte-identical, every file the agent docs name present). `dist/` keeps this version and the previous one.
4. Push `main`. Wait until CI and CodeQL succeed on that exact commit, then check that open Dependabot, code-scanning and secret-scanning alerts are 0. A Maven Central 429 in a target job is a rerun, not a code fix.
5. Publish with the archive from step 3, never another builder's asset names:

   ```powershell
   gh release create vX.Y.Z dist/Minecraft-Forge-X.Y.Z.zip dist/Minecraft-Forge-X.Y.Z.zip.sha256 --title vX.Y.Z --notes-file NOTES.md
   ```

   Never push a tag before CI is green, never move a published tag, never replace a published asset. A mistake gets a new patch version.
6. Download the published assets into an empty folder, check `sha256sum -c Minecraft-Forge-X.Y.Z.zip.sha256` and compare the bytes with `dist/`.
7. Install on this PC from the release tree (Windows PowerShell 5.1 or pwsh):

   ```powershell
   .\Minecraft-Forge.ps1 install --force
   & "$env:LOCALAPPDATA\Minecraft-Tools\Minecraft-Forge\Minecraft-Forge.cmd" doctor
   ```

   The installed `doctor` reports the new version and `ready: true`; the source tree's `doctor` shows `discovery.skill_copies` ok (installed skill equal by content hash). Installing from a checkout also refreshes changed private guides (`local/guides/*.md`, the replaced copy kept as `.bak-<time>`). One `.bak-*` rollback of the previous install stays beside it.
