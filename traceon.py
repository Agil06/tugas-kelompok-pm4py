"""Launch the Traceon desktop workbench with ``python -m traceon``."""

from multiprocessing import freeze_support

from bpic17_app.__main__ import main


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
