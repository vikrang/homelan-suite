Drop any `.py` script into this folder (`scripts/autostart_py/`) and it will
automatically launch at system boot alongside HomeLAN Suite!

- Files starting with `_` (like `_disabled.py`) are ignored.
- Each script's output is logged to `data/logs/py_<scriptname>.log`.
- You can also register scripts stored anywhere else on disk by listing their
  full paths in `scripts/autostart_scripts.txt`.
