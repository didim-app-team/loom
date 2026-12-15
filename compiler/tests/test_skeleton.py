"""M1 skeleton: compiler package is importable under the monorepo .venv."""

from __future__ import annotations


def test_compiler_package_importable() -> None:
    import compiler

    assert isinstance(compiler.__version__, str)
    assert compiler.__version__
