"""Lets `python3 -m godot_monkey` work in a clone. The tool itself is the addon folder."""
import os
import runpy

if __name__ == "__main__":  # no pathlib here: a very old Python must get as far as our message about it
    here = os.path.dirname(os.path.abspath(__file__))
    runpy.run_path(os.path.join(here, "addons", "godot_monkey"), run_name="__main__")
