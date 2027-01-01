"""What PyInstaller packages as the desktop app's server: it only hands over to ``app.desktop``."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from app.desktop import main

    sys.exit(main())
