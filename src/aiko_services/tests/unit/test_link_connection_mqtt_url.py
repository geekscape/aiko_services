# Usage
# ~~~~~
# pytest [-s] unit/test_link_connection_mqtt_url.py
#
# Unit tests for parse_link_url() of the StoreForward link connection
# (main/store_forward/link_connection_mqtt.py).  No MQTT server is used
#
# To Do
# ~~~~~
# - None, yet !

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.main.store_forward.link_connection_mqtt import (
    DEFAULT_CONNECT_TIMEOUT, DEFAULT_KEEPALIVE, DEFAULT_PORT, parse_link_url)

def test_parse_link_url_defaults():
    configuration = parse_link_url("mqtt://server.example")
    assert configuration == {
        "host": "server.example", "port": DEFAULT_PORT,
        "username": None, "password": None,
        "keepalive": DEFAULT_KEEPALIVE,
        "connect_timeout": DEFAULT_CONNECT_TIMEOUT}

def test_parse_link_url_all_parts(tmp_path):
    password_file = tmp_path / "password"
    password_file.write_text("secret\n")
    configuration = parse_link_url(
        f"mqtt://edge@server.example:9883/?password_file={password_file}"
        "&keepalive=10&connect_timeout=5")
    assert configuration["host"] == "server.example"
    assert configuration["port"] == 9883
    assert configuration["username"] == "edge"
    assert configuration["password"] == "secret"
    assert configuration["keepalive"] == 10.0
    assert configuration["connect_timeout"] == 5.0

@pytest.mark.parametrize("link_url, diagnostic", [
    (None, "must be a string"),
    ("http://server.example", 'scheme must be "mqtt"'),
    ("mqtts://server.example", 'scheme must be "mqtt"'),
    ("mqtt://", "no host"),
    ("mqtt://edge:secret@server.example", "must not contain a password"),
    ("mqtt://server.example:port", "port is not valid"),
    ("mqtt://server.example/?unknown=1", "query parameter unknown"),
    ("mqtt://server.example/?keepalive=0", "must be more than 0"),
    ("mqtt://server.example/?connect_timeout=x", "must be a number"),
    ("mqtt://server.example/?password_file=/p", "needs a user name"),
    ("mqtt://edge@server.example/?password_file=/nonexistent/p",
        "not readable")
])
def test_parse_link_url_invalid(link_url, diagnostic):
    with pytest.raises(ValueError, match=diagnostic):
        parse_link_url(link_url)

def test_parse_link_url_password_not_in_diagnostic():
    with pytest.raises(ValueError) as error:
        parse_link_url("ftp://edge:secret@server.example")
    assert "secret" not in str(error.value)
