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

"""Unit tests for exercising ``pytest-jubilant-bdd``'s substitutions feature."""

from unittest.mock import MagicMock

import pytest
from constants import SUBSTITUTION_TESTS
from pytest_bdd.scenario import scenario
from pytest_mock import MockerFixture

from pytest_jubilant_bdd import Context


@pytest.fixture(scope="function", autouse=True)
def _mock_machine_architecture(mocker: MockerFixture) -> None:
    """Mock the architecture of the host environment to be `x86_64`.

    This ensure that the substitution units tests will pass even
    if they are run in an environment that is unsupported by
    ``pytest-jubilant-bdd`` for running BDD tests.
    """
    mocker.patch("platform.machine", return_value="x86_64")


class TestSubstitutions:
    """Test ``pytest-jubilant-bdd``'s substitutions feature."""

    @staticmethod
    @scenario(SUBSTITUTION_TESTS, "Juju architecture substitution")
    def test_juju_architecture(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test the ``${runtime.juju_architecture}`` substitution."""
        model = "test"

        assert model in context.models
        set_model_constraints_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "set-model-constraints"
        ]
        assert len(set_model_constraints_calls) == 1
        assert set_model_constraints_calls[0].args[0] == [
            "juju",
            "set-model-constraints",
            "--model",
            model,
            "arch=amd64",
        ]
