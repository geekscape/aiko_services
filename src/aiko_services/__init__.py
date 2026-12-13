import aiko_services.main

# Hatch writes this file during a build, with the version derived from the
# Git tags.  A source checkout that has not been built falls back to the
# installed distribution's metadata, then to a clearly invalid placeholder
try:
    from aiko_services._version import version as __version__
except ModuleNotFoundError:
    from importlib.metadata import PackageNotFoundError, version
    try:
        __version__ = version("aiko_services")
    except PackageNotFoundError:
        __version__ = "0.0.0+unknown"

__id__ = "2026-11-23_b"

from aiko_services.main import *
aiko.id = __id__        # aiko = main.process.ProcessData
process = aiko.process

# The Dashboard lives in the actors tier (s_01_RepositoryLayout), so the
# plug-in interface is re-exported here, in the facade, and not by
# "main/__init__.py".  A plug-in keeps using "aiko.ServiceFrame", and
# "main" does not import "actors"
from aiko_services.ide.tui.dashboard import (  # noqa: E402, F401
    FrameCommon, LogLevelPopupMenu, LogUI, ServiceFrame,
)
