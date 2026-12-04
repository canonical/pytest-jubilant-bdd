# Copyright 2026 Canonical Ltd.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Custom ``pytest-bdd`` parsers."""

__all__ = [
    "StepTemplate",
    "flexible",
    "make_dict",
    "make_dir",
    "make_file",
    "make_list",
    "make_path",
    "make_storage_directive",
]

import ast
import os
import re
from pathlib import Path
from string import Template
from typing import Any

from pytest_bdd.parsers import StepParser

_FIND_OPTIONAL_REGEX = re.compile(r"%.*?%|\[((?:[^]%]|%.*?%)+?)]")
r"""Regular expression that matches any clause encapsulated in square brackets (``[`` and ``]``).

Does not match any bracket characters wrapped surrounded with percent signs (``%``).

Notes:
    This pattern uses a "Match and Skip" strategy to extract text inside square brackets
    [like this] while safely ignoring any closing brackets "]" that are trapped inside percent
    blocks %...%.

    Breakdown:

    %.*?%               -> SKIP SIDE: Matches and consumes an entire %block% so the engine
                           skips looking for brackets inside it. No capture group here.
    |                   -> OR
    \[                  -> MATCH SIDE: Matches a literal opening square bracket.
    (                   -> START CAPTURE GROUP 1: The text we actually want to extract.
      (?:               -> Non-capturing group to evaluate inner contents step-by-step:
        [^\]%]          -> Option A: Match any character that is NOT a closing bracket "]" or "%".
        |               -> OR
        %.*?%           -> Option B: Consume an entire nested %block% as a single unit,
                           preventing internal patterns from triggering a premature cut-off.
      )+?               -> Repeat these options lazily, matching as little as possible...
    )                   -> END CAPTURE GROUP 1.
    \]                  -> ...until hitting the true literal closing square bracket.

Examples:
    >>> "[from channel 'latest/stable']"
    >>> "[on base 'ubuntu@24.04']"
    >>> "%(?P<units>'[^']+')%"  # Does not match.
"""

_CONJUNCTION_REGEX = r"(?:\s*,?\s*(?:and\s+)?)?"
"""Regular expression that matches the separator joining optional clauses.

Matches any combination of surrounding whitespace, an optional comma, and an
optional ``and`` keyword (for example ``' '``, ``', '``, ``' and '``, or
``', and '``). Prepended to every optional clause regex so optional clauses
can be joined with natural conjunctions in any order.
"""

_REPLACE_BRACES_REGEX = re.compile(r"%.*?%|\{(\w+)}")
"""Regular expression that replaces braces (``{`` and ``}``) in a Gherkin step template.

Used to substitute text in Gherkin step with a named capture group.
"""

_STRIP_OPTIONAL_REGEX = re.compile(r"%.*?%|(\s*\[((?:[^]%]|%.*?%)+?)])")
"""Regular expression that matches optional clauses from a Gherkin step template for extraction.

Functionally similar to ``_FIND_OPTIONAL_REGEX``, but includes
square brackets and optional whitespace in capture group 1.
"""

_STRIP_PERCENT_SIGN_REGEX = re.compile(r"%(.*?)%")
"""Regular express that matches the content in between two percent signs.

Used to strip percent signs before assembling the final regex for matching Gherkin steps.
"""

_AUTOCAST_KEYWORDS = {
    "true": True,
    "false": False,
}
"""Mapping of Juju values to their Python equivalents.

``ast.literal_eval`` only accepts Python literals like ``True`` and ``False``
whereas Juju users naturally write booleans in lowercase ``true`` and ``false``.
"""


class flexible(StepParser):  # noqa N802
    """``pytest-bdd`` parser with optional, reorderable clauses encapsulated in brackets.

    Optional clauses can be omitted, reordered, and joined with natural
    conjunctions (whitespace, ``and``, a comma, or a combination such as
    ``, and``).

    Examples:
        >>> flexible("I deploy '{app}' [from channel '{channel}'] [with base '{base}']")
        ... # {app: str, channel: str | None, base: str | None}
        >>> # "I deploy 'slurmctld' from channel 'latest/edge' and on base 'ubuntu@24.04'"
    """

    def __init__(self, pattern: str) -> None:
        super().__init__(pattern)
        self._required_regex, self._optional_regexes = self._compile(pattern)

    def parse_arguments(self, name: str) -> dict[str, Any] | None:
        """Parse fields in Gherkin step.

        Args:
            name: Gherkin step content.

        Returns:
            A dictionary containing pytest fixture values.
        """
        required_match = self._required_regex.match(name)
        if not required_match:
            return None

        result = {k: v for k, v in required_match.groupdict().items() if v is not None}
        tail = name[required_match.end() :]
        for optional_regex in self._optional_regexes:
            optional_match = optional_regex.search(tail)
            if optional_match:
                result.update(
                    {k: v for k, v in optional_match.groupdict().items() if v is not None}
                )
                tail = tail[: optional_match.start()] + tail[optional_match.end() :]
            else:  # Set value of fixture(s) to `None` is there is no match.
                result.update(dict.fromkeys(optional_regex.groupindex))

        # Pattern is not a match if there are remaining characters left over.
        if tail.strip():
            return None

        return result

    def is_matching(self, name: str) -> bool:
        """Determine if Gherkin step matches the configured pattern.

        Args:
            name: Gherkin step content.

        Returns:
            ``True`` if the Gherkin step matches the handler. ``False`` if otherwise.
        """
        return self.parse_arguments(name) is not None

    def _compile(self, pattern: str) -> tuple[re.Pattern[str], list[re.Pattern[str]]]:
        """Compile a Gherkin step into multiple regexes.

        Args:
            pattern: ``pytest-bdd`` step pattern to compile into regular expressions.
        """
        optional_text = [match for match in _FIND_OPTIONAL_REGEX.findall(pattern) if match]
        optional_regexes = [
            re.compile(_CONJUNCTION_REGEX + self._build_regex(optional))
            for optional in optional_text
        ]

        # The lambda checks if group 1 matched ([] block), then replace with nothing "".
        # If group 1 didn't match, that means group 0 (% block) matched, so return it untouched.
        required_text = _STRIP_OPTIONAL_REGEX.sub(
            lambda match: "" if match.group(1) else match.group(0), pattern
        )
        # Strip trailing whitespace after `%` blocks so the required regex
        # doesn't require a trailing space when the step is used without
        # optional clauses.
        required_text = re.sub(r"%\s+$", "%", required_text)
        required_regex = re.compile(self._build_regex(required_text))

        return required_regex, optional_regexes

    def _build_regex(self, text: str) -> str:
        """Build a regular expression from a ``pytest-bdd`` step.

        Converts '{name}' placeholders to '(?P<name>[^']+)' regular expression groups.

        Args:
            text: Text containing ``pytest-bdd`` placeholders.
        """
        # Match content between two % signs, and keep only the content (\1)
        return _STRIP_PERCENT_SIGN_REGEX.sub(
            r"\1",
            # Replace braces not encapsulated by two % signs with named capture group.
            _REPLACE_BRACES_REGEX.sub(
                lambda match: f"(?P<{name}>[^']+)" if (name := match.group(1)) else match.group(0),
                text,
            ),
        )


class StepTemplate(Template):
    """Substitute identifiers in steps before parsing with values evaluated at test runtime.

    Examples:
        >>> step = StepTemplate(
        ...     "Given I add model 'test' with constraints 'arch=${runtime.juju_arch}'"
        ... )
        >>> step.substitute({"runtime.juju_arch": "amd64"})
        ... # Given I add model 'test' with constraints 'arch=amd64'
    """

    idpattern = r"[a-z][_a-z0-9]*(?:\.[_a-z][_a-z0-9]*)*"


def autocast(value: str) -> Any:
    """Autocast value to the 'best-fitting' Python type.

    Args:
        value: Value to cast to the best-fitting Python type.
    """
    try:
        return ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return _AUTOCAST_KEYWORDS.get(value.lower(), value)


def make_dict(value: str | None) -> dict[str, Any]:
    """Make a Python dictionary ``{'k': 'v'}`` from string ``k=v``."""
    if value is None:
        return {}

    matches = re.findall(r'([\w-]+)=("[^"]*"|\S+)', value)
    return {k: autocast(v.strip('"')) for k, v in matches}


def make_list(value: str | None) -> list[Any]:
    """Make a Python list ``['n1', 'n2', 'n3']`` from a serial list ``n1, n2, and n3``."""
    if value is None:
        return []

    matches = re.findall(r"'([^']+)'", value)
    return [autocast(match) for match in matches]


def make_path(value: str | None) -> Path | None:
    """Make a :class:`Path` object from a string.

    Raises:
        FileNotFoundError: Raised if the provided path doesn't exist on the system.
    """
    if value is None:
        return None

    path = Path(os.path.expandvars(value)).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"No such file or directory: '{path}'") from None

    return path


def make_dir(value: str | None) -> Path | None:
    """Make a :class:`Path` object from a directory path.

    Raises:
        FileNotFoundError: Raised if the provided directory doesn't exist.
        NotADirectoryError: Raised if the provided directory is a file and not a directory.
    """
    directory = make_path(value)
    if directory is None:
        return None

    if directory.is_file():
        raise NotADirectoryError(f"Directory is a file: '{directory}'") from None

    return directory


def make_file(value: str | None) -> Path | None:
    """Make a :class:`Path` object from a file path.

    Raises:
        FileNotFoundError: Raised if the provided file doesn't exist.
        IsADirectoryError: Raised if the provided file is a directory and not a file.
    """
    file = make_path(value)
    if file is None:
        return None

    if file.is_dir():
        raise IsADirectoryError(f"File is a directory: '{file}'") from None

    return file


def make_storage_directive(value: str | None) -> dict[str, str]:
    """Make a storage-directive mapping from a Gherkin string.

    Args:
        value:
            The storage-directive string captured from the Gherkin step,
            or ``None`` when the storage clause is absent.

    Raises:
        ValueError:
            Raised if a directive has no ``=`` separator, or if its name or
            directive value is empty.
    """
    if value is None:
        return {}

    storage: dict[str, str] = {}
    for directive in value.split():
        name, separator, request = directive.partition("=")
        if not separator or not name:
            raise ValueError(
                f"Invalid storage directive: '{directive}'. Storage directives "
                f"must have the form 'name=directive', for example "
                f"'osd-standalone=loop,2G,3'."
            )
        if not request:
            raise ValueError(
                f"Invalid storage directive: '{directive}'. The storage directive value is empty."
            )
        storage[name] = request

    return storage
