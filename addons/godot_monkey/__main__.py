import sys

# Checked before the import: older versions fail in there with a confusing message.
if sys.version_info < (3, 8):
    sys.stderr.write("godot-monkey: needs Python 3.8 or newer. This is Python %d.%d.\n" % tuple(sys.version_info[:2]))
    sys.exit(2)

if __package__:
    from .cli import main  # noqa: E402
else:  # started by its folder path, as the editor addon does
    from cli import main  # noqa: E402

sys.exit(main())
