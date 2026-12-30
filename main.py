"""
main.py
-------
CLI entry point for digital-filmprint.

Usage:
    python main.py                       # auto-detect the .zip in data/
    python main.py path/to/export.zip    # explicit ZIP or CSV path
    python main.py --menu               # local web menu with file upload
    python main.py --username dave       # import a public profile
"""

from src.report_builder import main

if __name__ == "__main__":
    main()
