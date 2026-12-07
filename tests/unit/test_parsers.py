#!/usr/bin/env python3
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

"""Unit tests for the ``flexible`` parser, ``StepTemplate`` runtime substitution, and step converters."""

from pathlib import Path

import pytest
from pyfakefs.fake_filesystem import FakeFilesystem

from pytest_jubilant_bdd import flexible, make_dir, make_file, make_path, make_storage_directive

# ruff: disable[SLF001]
from pytest_jubilant_bdd._parsers import StepTemplate


class TestFlexible:
    """Test the ``flexible`` parser."""

    @pytest.fixture(scope="class")
    @classmethod
    def parser(cls) -> flexible:
        """Flexible Gherkin step parsing function."""
        return flexible(
            "I add machines [on base '{base}'] [with constraints '{constraints}'] [in model '{model}']"
        )

    def test_matches_whitespace_joined_optional_clauses(self, parser) -> None:
        """Optional clauses joined only by whitespace still match."""
        result = parser.parse_arguments(
            "I add machines on base 'ubuntu@24.04' with constraints 'mem=8G'"
        )

        assert result == {"base": "ubuntu@24.04", "constraints": "mem=8G", "model": None}

    def test_matches_and_joined_optional_clauses(self, parser) -> None:
        """Optional clauses joined with ``and`` are matched and parsed."""
        result = parser.parse_arguments(
            "I add machines on base 'ubuntu@24.04' and with constraints 'mem=8G'"
        )

        assert result == {"base": "ubuntu@24.04", "constraints": "mem=8G", "model": None}

    def test_matches_comma_joined_optional_clauses(self, parser) -> None:
        """Optional clauses joined with a bare comma are matched and parsed."""
        result = parser.parse_arguments(
            "I add machines on base 'ubuntu@24.04', with constraints 'mem=8G'"
        )

        assert result == {"base": "ubuntu@24.04", "constraints": "mem=8G", "model": None}

    def test_matches_oxford_comma_joined_optional_clauses(self, parser) -> None:
        """Optional clauses joined with ``, and`` are matched and parsed."""
        result = parser.parse_arguments(
            "I add machines on base 'ubuntu@24.04', and with constraints 'mem=8G'"
        )

        assert result == {"base": "ubuntu@24.04", "constraints": "mem=8G", "model": None}

    def test_matches_and_between_required_and_first_optional_clause(self, parser) -> None:
        """An ``and`` between the required text and the first optional clause matches."""
        result = parser.parse_arguments("I add machines and on base 'ubuntu@24.04'")

        assert result == {"base": "ubuntu@24.04", "constraints": None, "model": None}

    def test_matches_reordered_optional_clauses_joined_by_and(self, parser) -> None:
        """Optional clauses joined with ``and`` are matched in any order."""
        result = parser.parse_arguments(
            "I add machines in model 'test' and with constraints 'mem=8G' on base 'ubuntu@24.04'"
        )

        assert result == {"base": "ubuntu@24.04", "constraints": "mem=8G", "model": "test"}

    def test_matches_and_joined_percent_block_optional_clause(self) -> None:
        """An optional clause starting with a ``%...%`` block supports ``and`` joins."""
        parser = flexible(
            r"all agents are %'(?P<status>[^']+)'% [in %models? '(?P<models>[^']+)'%]"
        )

        result = parser.parse_arguments("all agents are 'idle' and in models 'test'")

        assert result == {"status": "idle", "models": "test"}

    def test_returns_none_when_conjunction_is_dangling(self, parser) -> None:
        """A trailing ``and`` with no following clause is not matched."""
        result = parser.parse_arguments("I add machines on base 'ubuntu@24.04' and")

        assert result is None

    def test_returns_none_when_conjunction_is_doubled(self, parser) -> None:
        """A doubled ``and`` between clauses is not matched."""
        result = parser.parse_arguments(
            "I add machines on base 'ubuntu@24.04' and and with constraints 'mem=8G'"
        )

        assert result is None

    def test_returns_none_when_comma_is_trailing(self, parser) -> None:
        """A trailing comma with no following clause is not matched."""
        result = parser.parse_arguments("I add machines on base 'ubuntu@24.04',")

        assert result is None


class TestStepTemplate:
    """Test the ``StepTemplate`` runtime step-text substitution parser."""

    def test_substitutes_dotted_identifier(self) -> None:
        """An unbraced dotted identifier is substituted with its mapped value."""
        template = StepTemplate(
            "Given I add model 'test' with constraints 'arch=$runtime.juju_architecture mem=4G'"
        )

        result = template.substitute({"runtime.juju_architecture": "amd64"})

        assert result == "Given I add model 'test' with constraints 'arch=amd64 mem=4G'"

    def test_substitutes_braced_dotted_identifier(self) -> None:
        """A braced dotted identifier is substituted with its mapped value."""
        template = StepTemplate(
            "Given I add model 'test' with constraints 'arch=${runtime.juju_architecture}'"
        )

        result = template.substitute({"runtime.juju_architecture": "amd64"})

        assert result == "Given I add model 'test' with constraints 'arch=amd64'"

    def test_substitutes_multiple_identifiers(self) -> None:
        """Every dotted identifier in the template is substituted."""
        template = StepTemplate("arch=$runtime.juju_architecture on os=$runtime.os")

        result = template.substitute(
            {"runtime.juju_architecture": "amd64", "runtime.os": "ubuntu@24.04"}
        )

        assert result == "arch=amd64 on os=ubuntu@24.04"

    def test_matches_dotted_identifier_as_single_unit(self) -> None:
        """A dotted identifier is matched as one unit, not segment by segment.

        Notes:
            This distinguishes ``StepTemplate`` from ``string.Template``:
            the stock ``idpattern`` stops at the first ``.``, so
            ``$runtime.juju_architecture`` would substitute ``runtime``
            and leave ``.juju_architecture`` as literal text.
        """
        template = StepTemplate("a=$runtime b=$runtime.juju_architecture")

        result = template.substitute({"runtime": "RUNTIME", "runtime.juju_architecture": "amd64"})

        assert result == "a=RUNTIME b=amd64"

    def test_escapes_dollar_sign(self) -> None:
        """``$$`` escapes to a literal ``$``."""
        template = StepTemplate("cost is 5$$")

        result = template.substitute({"runtime.juju_architecture": "amd64"})

        assert result == "cost is 5$"

    def test_safe_substitute_leaves_unmatched_identifiers_untouched(self) -> None:
        """``safe_substitute`` leaves identifiers missing from the mapping as-is.

        Notes:
            The ``pytest_bdd_before_step`` hook in ``_main.py`` runs
            ``safe_substitute`` on every step name, so step text that
            contains shell variables (for example ``echo $HOME``) must
            pass through unchanged.
        """
        template = StepTemplate("I execute 'echo $HOME && echo $path' on unit 'x'")

        result = template.safe_substitute({"runtime.juju_architecture": "amd64"})

        assert result == "I execute 'echo $HOME && echo $path' on unit 'x'"

    def test_substitute_raises_for_unmatched_identifier(self) -> None:
        """``substitute`` raises ``KeyError`` for an identifier not in the mapping.

        Notes:
            This pins why the ``pytest_bdd_before_step`` hook uses
            ``safe_substitute`` rather than ``substitute``: step text may
            legitimately contain ``$`` identifiers that have no runtime
            mapping.
        """
        template = StepTemplate("I execute 'echo $home' on unit 'x'")

        with pytest.raises(KeyError):
            template.substitute({"runtime.juju_architecture": "amd64"})


class TestMakeStorage:
    """Test the ``make_storage_directive`` storage-directive converter."""

    def test_raises_when_directive_is_missing_a_separator(self) -> None:
        """``make_storage_directive`` raises when a directive has no ``=`` separator."""
        with pytest.raises(ValueError, match="Invalid storage directive: 'osd-standalone'"):
            make_storage_directive("osd-standalone")

    def test_raises_when_directive_name_is_empty(self) -> None:
        """``make_storage_directive`` raises when a directive has an empty name."""
        with pytest.raises(ValueError, match="Invalid storage directive: '=loop,2G,3'"):
            make_storage_directive("=loop,2G,3")

    def test_raises_when_directive_value_is_empty(self) -> None:
        """``make_storage_directive`` raises when a directive has an empty value."""
        with pytest.raises(ValueError, match="storage directive value is empty"):
            make_storage_directive("osd-standalone=")


class TestMakePath:
    """Test the ``make_path`` path converter."""

    def test_returns_none_when_value_is_none(self) -> None:
        """Test that ``make_path`` returns ``None`` when the optional clause is absent."""
        assert make_path(None) is None

    def test_returns_path_when_path_exists(self, fs: FakeFilesystem) -> None:
        """Test that ``make_path`` returns a ``Path`` when the path exists."""
        fs.create_file("/tmp/fake.charm")

        assert make_path("/tmp/fake.charm") == Path("/tmp/fake.charm")

    def test_returns_path_when_path_is_directory(self, fs: FakeFilesystem) -> None:
        """Test that ``make_path`` accepts directories, unlike ``make_file`` and ``make_dir``."""
        fs.create_dir("/tmp/charm-dir")

        assert make_path("/tmp/charm-dir") == Path("/tmp/charm-dir")

    def test_expands_environment_variables(
        self, fs: FakeFilesystem, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``$VAR`` references in the path are expanded before the existence check."""
        fs.create_file("/tmp/fake.charm")
        monkeypatch.setenv("CHARM_DIR", "/tmp")

        assert make_path("$CHARM_DIR/fake.charm") == Path("/tmp/fake.charm")

    def test_expands_home_directory(
        self, fs: FakeFilesystem, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A leading ``~`` is expanded to the home directory before the existence check."""
        fs.create_file("/home/ubuntu/fake.charm")
        monkeypatch.setenv("HOME", "/home/ubuntu")

        assert make_path("~/fake.charm") == Path("/home/ubuntu/fake.charm")

    def test_raises_when_path_does_not_exist(self, fs: FakeFilesystem) -> None:
        """Test that ``make_path`` raises when the path does not exist."""
        with pytest.raises(
            FileNotFoundError, match="No such file or directory: '/does/not/exist'"
        ):
            make_path("/does/not/exist")


class TestMakeDir:
    """Test the ``make_dir`` path converter."""

    def test_returns_none_when_value_is_none(self) -> None:
        """Test that ``make_dir`` returns ``None`` when the optional clause is absent."""
        assert make_dir(None) is None

    def test_returns_path_when_directory_exists(self, fs: FakeFilesystem) -> None:
        """Test that ``make_dir`` returns a ``Path`` when the directory exists."""
        fs.create_dir("/tmp/reframe_benchmarks")

        assert make_dir("/tmp/reframe_benchmarks") == Path("/tmp/reframe_benchmarks")

    def test_raises_when_path_does_not_exist(self, fs: FakeFilesystem) -> None:
        """Test that ``make_dir`` raises when the path does not exist."""
        with pytest.raises(
            FileNotFoundError, match="No such file or directory: '/does/not/exist'"
        ):
            make_dir("/does/not/exist")

    def test_raises_when_directory_is_file(self, fs: FakeFilesystem) -> None:
        """Test that ``make_dir`` raises when the path is a file."""
        fs.create_file("/home/ubuntu/.ssh/juju_id_ed25519")

        with pytest.raises(
            NotADirectoryError, match="Directory is a file: '/home/ubuntu/.ssh/juju_id_ed25519'"
        ):
            make_dir("/home/ubuntu/.ssh/juju_id_ed25519")


class TestMakeFile:
    """Test the ``make_file`` path converter."""

    def test_returns_none_when_value_is_none(self) -> None:
        """Test that ``make_file`` returns ``None`` when the optional clause is absent."""
        assert make_file(None) is None

    def test_returns_path_when_file_exists(self, fs: FakeFilesystem) -> None:
        """Test that ``make_file`` returns a ``Path`` when the file exists."""
        fs.create_file("/home/ubuntu/.ssh/juju_id_ed25519")

        assert make_file("/home/ubuntu/.ssh/juju_id_ed25519") == Path(
            "/home/ubuntu/.ssh/juju_id_ed25519"
        )

    def test_raises_when_path_does_not_exist(self, fs: FakeFilesystem) -> None:
        """Test that ``make_file`` raises when the path does not exist."""
        with pytest.raises(
            FileNotFoundError, match="No such file or directory: '/does/not/exist'"
        ):
            make_file("/does/not/exist")

    def test_raises_when_file_is_directory(self, fs: FakeFilesystem) -> None:
        """Test that ``make_file`` raises when the path is a directory."""
        fs.create_dir("/tmp/reframe_benchmarks")

        with pytest.raises(
            IsADirectoryError, match="File is a directory: '/tmp/reframe_benchmarks'"
        ):
            make_file("/tmp/reframe_benchmarks")
