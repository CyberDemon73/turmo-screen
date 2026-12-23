"""Import this first: gives a test its own empty home, so it never reads or writes the real one."""
import os
import tempfile

HOME = os.path.realpath(tempfile.mkdtemp(prefix="turmo-test-"))  # the short names of macOS and Windows resolved
os.environ.update(HOME=HOME, USERPROFILE=HOME, APPDATA=HOME, LOCALAPPDATA=HOME, XDG_CONFIG_HOME=HOME + "/config",
                  XDG_DATA_HOME=HOME + "/data", CLAUDE_CONFIG_DIR=HOME + "/claude", QT_QPA_PLATFORM="offscreen")
os.environ.pop("OPENCODE_DB", None)
os.environ.pop("OPENCODE_API_KEY", None)
