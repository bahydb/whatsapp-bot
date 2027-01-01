"""Loads a heavy module only when one of its attributes is actually used."""

import importlib
import sys
from types import ModuleType
from typing import Any


class LazyModule:
    """Proxy that imports the named module on first normal attribute access."""

    def __init__(self, module_name: str) -> None:
        self._module_name = module_name

    def _load(self) -> ModuleType:
        module = sys.modules.get(self._module_name)
        if module is None:
            module = importlib.import_module(self._module_name)
        return module

    def __getattr__(self, name: str) -> Any:
        # Ignore Python and test-runner dunder probes so they do not trigger an import.
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return getattr(self._load(), name)

    def __repr__(self) -> str:
        return f"<LazyModule {self._module_name!r}>"
