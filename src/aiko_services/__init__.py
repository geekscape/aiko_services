import warnings

# "python -m aiko_services.main.recorder" imports this package first, which
# imports that module.  "runpy" then shows a warning, because Python runs the
# module one more time as "__main__".  That is correct here: the Interfaces
# name their Implementations by module path, so they never use that copy
warnings.filterwarnings("ignore", category=RuntimeWarning,
    message=r"'aiko_services\..*' found in sys\.modules after import of")

import aiko_services.main

__version__ = "0.8-dev"
__id__ = "2026-12-18_c"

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
