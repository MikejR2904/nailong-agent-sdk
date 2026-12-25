"""The SDK tests' HTTP provider, read from its file because both suites are named ``tests``."""

from importlib import util
from pathlib import Path

_SOURCE = Path(__file__).resolve().parents[4] / "tests" / "support" / "fake_provider.py"
_spec = util.spec_from_file_location("sdk_fake_provider", _SOURCE)
_module = util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
FakeProvider, text = _module.FakeProvider, _module.text
