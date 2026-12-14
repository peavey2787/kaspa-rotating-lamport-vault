"""Loads fee-study modules by path, so the wallet runs the very code the
study's security suite checks (no copies, no sys.path changes)."""
import importlib.util
from pathlib import Path

STUDY = Path(__file__).resolve().parent.parent / "fee-study"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, STUDY / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
