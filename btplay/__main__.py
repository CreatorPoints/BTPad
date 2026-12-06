import os
import sys

_pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _pkg_parent not in sys.path:
    sys.path.insert(0, _pkg_parent)

from btplay.cli import main

if __name__ == "__main__":
    sys.exit(main())
