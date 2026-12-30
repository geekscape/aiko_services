# Aiko Services: isolation of all tests from the MQTT server of the user
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The usual case is AIKO_NAMESPACE unset, so the namespace is "aiko".  The
# topics of a test are then those of the Services that a developer runs on the
# same host.  No test may reach that MQTT server.  The environment below names
# a port that has no server, for the tests and for the processes that they
# start.  A test that needs a server starts a private one, with
# "integration/mqtt_server.py".
#
# pytest imports this file before the tests, and thus before aiko_services.
# It ignores the AIKO_MQTT_HOST and AIKO_MQTT_PORT of the shell.

import os

os.environ["AIKO_MQTT_HOST"] = "127.0.0.1"
os.environ["AIKO_MQTT_PORT"] = "1"
