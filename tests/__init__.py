import os

# Keep the generated catalogue small in tests (100 = original small demo; the app default is 1,000 per category).
os.environ.setdefault("CATALOG_TARGET", "100")
