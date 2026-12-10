import os
import sys

from .guard import CHILD_ENV, supervise

# The first process only supervises (standard library only); the app runs in a child it restarts
# after a crash. PROTON_VPN_QT_NO_GUARD=1 runs the app in this process (debugging, tests).
if not os.environ.get(CHILD_ENV) and not os.environ.get("PROTON_VPN_QT_NO_GUARD"):
    sys.exit(supervise(sys.argv[1:]))

# Proton loads its keyring, HTTP and NetworkManager modules lazily. Load them before PySide:
# PySide's import hook reads the source of every module imported after it, which made start-up
# take 17 s instead of 8 s at idle, and minutes on a busy laptop (measured 4 Dec).
from proton.vpn.core.api import ProtonVPNAPI  # noqa: E402
from proton.vpn.core.session_holder import ClientTypeMetadata  # noqa: E402

ProtonVPNAPI(ClientTypeMetadata(type="gui")).is_user_logged_in()

from .app import main  # noqa: E402  (after the preload above, on purpose)

code = main()
# Leave without destroying Qt and QML objects: tearing them down on the way out segfaulted on
# Qt 6.8, and the crash guard would then restart an app the user just quit.
import logging  # noqa: E402

logging.shutdown()
sys.stdout.flush()
sys.stderr.flush()
os._exit(code)
