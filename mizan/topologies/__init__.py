"""The list of circuits the app knows. To add one, write a Topology class and list it here."""
from .miller import MillerOTA
from .ota5t import OTA5T

CLASSES = [OTA5T, MillerOTA]
TOPOLOGIES = {t.id: t for cls in CLASSES for t in (cls(False), cls(True))}
