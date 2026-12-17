"""Constants for the Lupus Electronics integration."""

from datetime import timedelta

DOMAIN = "lupus"

FAST_INTERVAL = timedelta(seconds=2)
SLOW_INTERVAL = timedelta(seconds=60)

CONF_DEVICE_IDS = "device_ids"
CONF_MODEL = "model"
PANEL_MODELS = ("XT1 Plus", "XT2", "XT2 Plus", "XT3", "XT4")
CONF_CODE = "code"
CONF_HOME1 = "home1"
CONF_HOME2 = "home2"
CONF_HOME3 = "home3"
HIDDEN = "hidden"
HOME_STATES = ("armed_home", "armed_night", "armed_vacation", "armed_custom_bypass")
DEFAULT_HOME_STATES = {
    CONF_HOME1: "armed_home",
    CONF_HOME2: "armed_night",
    CONF_HOME3: "armed_custom_bypass",
}

MANUFACTURER = "Lupus Electronics"

AUTO_OFF_MAX_MINUTES = 180

# PEM of the panel certificate, pinned when the user trusts a self-signed one.
CONF_CERTIFICATE = "certificate"
