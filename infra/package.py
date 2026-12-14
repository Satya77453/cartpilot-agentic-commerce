"""Build and validate the Azure runtime archive locally before provisioning resources."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
target = root / "build/app.zip"
target.parent.mkdir(exist_ok=True)
files = [root / "requirements.txt", root / "config/policy.yaml",
         root / "cartpilot/data/live/dummyjson_products.json"]
files.extend((root / "cartpilot").rglob("*.py"))
files.extend(f for f in (root / "cartpilot/web").iterdir() if f.suffix in {".html", ".css", ".js", ".png"})
with ZipFile(target, "w", ZIP_DEFLATED) as archive:
    for path in sorted(files):
        archive.write(path, path.relative_to(root).as_posix())
with ZipFile(target) as archive:
    required = {"cartpilot/data/seed.py", "cartpilot/data/live_catalog.py", "cartpilot/server.py", "cartpilot/web/index.html"}
    if not required.issubset(archive.namelist()) or archive.testzip():
        raise RuntimeError("Runtime package failed validation")
    print("Validated", len(archive.namelist()), "runtime files in", target)
