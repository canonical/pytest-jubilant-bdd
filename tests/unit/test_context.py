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

"""Unit tests for the ``Context`` internals in ``_context.py``."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from helpers import make_app_without_relation, make_status_json
from jubilant import Juju
from jubilant.statustypes import UnitStatus
from pytest_mock import MockerFixture

from pytest_jubilant_bdd import Context

# ruff: disable[SLF001]
from pytest_jubilant_bdd._context import _detect_juju_arch

# ruff: enable[SLF001]
from pytest_jubilant_bdd.errors import WaitError


class TestContext:
    """Test the ``Context`` class."""

    def test_returns_all_units_when_no_unit_names_given(
        self, mock_subprocess_run: MagicMock
    ) -> None:
        """Test ``get_units()`` with no unit names returns every unit across all models."""

        def _status_side_effect(*args: Any, **kwargs: Any) -> MagicMock:
            cmd = args[0]
            model_name = "m1"
            for index, arg in enumerate(cmd):
                if arg == "--model" and index + 1 < len(cmd):
                    model_name = cmd[index + 1]
                    break
            app = "app-one" if model_name == "m1" else "app-two"
            return MagicMock(
                stdout=make_status_json(
                    {app: make_app_without_relation(app)}, model_name=model_name
                ),
                stderr="",
            )

        mock_subprocess_run.side_effect = _status_side_effect

        context = Context()
        context.models.add("m1")
        context.models.add("m2")

        units = context.get_units()

        assert set(units) == {"app-one/0", "app-two/0"}
        assert all(isinstance(unit, UnitStatus) for unit in units.values())

    def test_raises_when_error_callable_returns_true(self, mocker: MockerFixture) -> None:
        """Test that ``wait`` raises ``WaitError`` when ``error`` returns ``True``."""
        mocker.patch("time.sleep")
        context = Context()

        def ready(context: Context) -> bool:
            return False

        def error(context: Context) -> bool:
            return True

        with pytest.raises(WaitError, match=r"Wait error function '.*error' returned `True`"):
            context.wait(ready, error=error)

    def test_get_juju_returns_registered_harness_for_default_model(self) -> None:
        """Test that ``get_juju()`` returns the registered harness of the default model."""
        context = Context()
        harness = Juju(model="dev-controller:foo")
        context.models.add_external("foo", harness)
        context.default_model = "foo"

        assert context.get_juju() is harness

    def test_get_juju_without_default_model_returns_unbound_harness(self) -> None:
        """Test that ``get_juju()`` with no default model returns an unbound harness."""
        context = Context()

        assert context.get_juju().model is None


class TestDetectJujuArch:
    """Test the ``_detect_juju_arch`` function."""

    def test_raises_when_architecture_unsupported(self, mocker: MockerFixture) -> None:
        """Test that ``_detect_juju_arch`` raises for an unsupported runtime architecture."""
        mocker.patch("platform.machine", return_value="mips64")

        with pytest.raises(
            NotImplementedError,
            match="Detected unsupported test runtime architecture: 'mips64'",
        ):
            _detect_juju_arch()
