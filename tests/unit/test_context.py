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
from pytest_jubilant_bdd._context import ModelMapping, _detect_juju_arch, stack

# ruff: enable[SLF001]
from pytest_jubilant_bdd.errors import WaitError


class TestStack:
    """Test the ``stack`` data structure."""

    def test_raises_when_popping_empty_stack(self) -> None:
        """Test that ``stack.pop`` raises ``IndexError`` on an empty stack."""
        stack_int = stack[int]()

        with pytest.raises(IndexError, match="Pop from an empty stack"):
            stack_int.pop()

    def test_raises_when_peeking_empty_stack(self) -> None:
        """Test that ``stack.peek`` raises ``IndexError`` on an empty stack."""
        stack_int = stack[int]()

        with pytest.raises(IndexError, match="Peek from an empty stack"):
            stack_int.peek()


class TestModelMapping:
    """Test the ``ModelMapping`` class."""

    def test_len(self, mock_subprocess_run: MagicMock) -> None:
        """Test that ``len()`` returns the number of tracked models."""
        mapping = ModelMapping()
        assert len(mapping) == 0

        mapping.add("m1")
        mapping.add("m2")

        assert len(mapping) == 2

    @pytest.mark.parametrize(
        "key",
        [
            pytest.param(1, id="int"),
            pytest.param(None, id="none"),
            pytest.param(("m1",), id="tuple"),
            pytest.param(3.14, id="float"),
        ],
    )
    def test_contains_non_string_key(self, key: object) -> None:
        """Test that ``__contains__`` returns ``False`` for a non-string key."""
        assert key not in ModelMapping()

    @pytest.mark.parametrize(
        ("models_to_destroy", "kwargs"),
        [
            pytest.param(("m1",), {}, id="explicit-names"),
            pytest.param((), {}, id="all-models"),
            pytest.param(
                ("m1", "m2"),
                {"force": True, "destroy_storage": True},
                id="with-kwargs",
            ),
        ],
    )
    def test_destroy(
        self,
        mocker: MockerFixture,
        mock_subprocess_run: MagicMock,
        models_to_destroy: tuple[str, ...],
        kwargs: dict[str, bool],
    ) -> None:
        """Test that ``destroy`` calls ``Juju.destroy_model`` for each requested model."""
        mock_destroy_model = mocker.patch.object(Juju, "destroy_model")
        mapping = ModelMapping()
        mapping.add("m1")
        mapping.add("m2")

        mapping.destroy(*models_to_destroy, **kwargs)

        expected_models = list(models_to_destroy) or ["m1", "m2"]
        actual_models = [call.args[0] for call in mock_destroy_model.call_args_list]
        assert actual_models == expected_models
        for call in mock_destroy_model.call_args_list:
            assert call.kwargs == kwargs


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
