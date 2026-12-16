"""Game system modules. settings.yaml picks one with  system: <key>."""

from .blades import Blades
from .coc import CallOfCthulhu
from .d20 import D20
from .generic import Generic
from .pbta import PbtA
from .swffg import StarWarsFFG

SYSTEMS = {cls.key: cls for cls in (Generic, D20, StarWarsFFG, CallOfCthulhu, PbtA, Blades)}


def get(key):
    """The system for a settings key; unknown keys fall back to generic."""
    return SYSTEMS.get(str(key or "generic").lower(), Generic)()
