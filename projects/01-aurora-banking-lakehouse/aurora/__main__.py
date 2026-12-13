"""Allow ``python -m aurora`` as a shortcut for the pipeline CLI."""

from aurora.pipeline import main

if __name__ == "__main__":
    raise SystemExit(main())
