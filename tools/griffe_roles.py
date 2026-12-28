"""A griffe extension: renders the docstrings' reStructuredText in the Markdown API reference.

The docstrings are written to read well in an editor and in ``help()``, with roles such as
``:class:`~labfsm.Tree``` and literal blocks after ``::``. mkdocstrings reads Markdown, which
would print both as they are. This turns roles into links, to the objects that the reference
documents, and literal blocks into highlighted Python. Enabled in ``mkdocs.yml``.
"""

from __future__ import annotations

import re
from textwrap import dedent
from typing import Any

import griffe

ROLE = re.compile(r":(?:class|meth|func|mod|attr|exc|data):`(~?)([\w.]+)`")
LITERAL = re.compile(r"::\n\n((?: {4}.*\n|\n)+)")


def _target(obj: griffe.Object, name: str) -> str | None:
    """Canonical path of what ``name`` means in the docstring of ``obj``."""
    scope: griffe.Object | None = obj
    while scope is not None:
        for path in (name, name.removeprefix(f"{scope.path}.")):
            try:
                return scope[path].canonical_path
            except (KeyError, griffe.AliasResolutionError, griffe.CyclicAliasError):
                pass
        scope = scope.parent
    return None


def convert(obj: griffe.Object, text: str) -> str:
    """The docstring ``text`` of ``obj``, as Markdown."""

    def link(match: re.Match[str]) -> str:
        short, name = match[1], match[2]
        label = name.rpartition(".")[2] if short else name
        target = _target(obj, name)
        if target is None:
            return f"`{label}`"
        # "optional": plain text if the reference leaves the object out
        return f'<autoref identifier="{target}" optional><code>{label}</code></autoref>'

    def fence(match: re.Match[str]) -> str:
        return f":\n\n```python\n{dedent(match[1]).strip()}\n```\n\n"

    return LITERAL.sub(fence, ROLE.sub(link, text + "\n")).rstrip()


class RestructuredText(griffe.Extension):
    """Converts every docstring once the package is loaded."""

    def on_package(self, *, pkg: griffe.Module, **kwargs: Any) -> None:
        """Convert the docstrings of ``pkg``."""
        self._visit(pkg)

    def _visit(self, obj: griffe.Object) -> None:
        if obj.docstring is not None:
            obj.docstring.value = convert(obj, obj.docstring.value)
        for member in obj.members.values():
            if not member.is_alias:
                self._visit(member)  # type: ignore[arg-type]
