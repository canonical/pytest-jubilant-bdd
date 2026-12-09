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

"""Unit tests for the Terragrunt stack tracking in ``_terragrunt.py``."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from helpers import (
    make_controller_info_json,
    make_controllers_json,
    make_show_model_json,
    make_terragrunt_dispatch,
    make_terragrunt_stack_output,
)

# ruff: disable[SLF001]
from pytest_jubilant_bdd._terragrunt import TerragruntStackMapping

# ruff: enable[SLF001]
from pytest_jubilant_bdd.errors import ControllerNotFoundError, TerragruntStackNotFoundError

STACK_CONTROLLER_UUID = "103db8a8-409c-4391-8aa6-2d96824d5459"
"""Controller UUID for a Terragrunt stack-provisioned controller."""

STACK_MODEL_UUID = "2fee4c16-f92c-475a-8e57-66a97058c7cb"
"""Model UUID for a Terragrunt stack-provisioned model."""

NO_CONTROLLER_MODEL_UUID = "6e41fba1-1101-4c27-8b89-2963e8942577"
"""UUID for a Terrgrunt provisioned model without a provisioned controller."""


def _make_stack(path: Path) -> Path:
    """Create a minimal Terragrunt stack directory at ``path``."""
    path.mkdir(parents=True, exist_ok=True)
    (path / "terragrunt.stack.hcl").touch()
    return path


class TestApply:
    """Test the ``TerragruntStackMapping.apply`` method."""

    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("", id="default-dir-name"),
            pytest.param("custom", id="explicit-name"),
        ],
    )
    def test_runs_terragrunt_apply_and_tracks_stack(
        self, tmp_path: Path, mock_subprocess_run: MagicMock, name: str
    ) -> None:
        """Test that ``apply`` runs ``terragrunt stack run apply`` and tracks the stack."""
        _make_stack(tmp_path)

        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path, name=name)

        expected_key = name or tmp_path.name
        assert mock_subprocess_run.call_args.args[0] == [
            "terragrunt",
            "stack",
            "run",
            "apply",
            "--non-interactive",
            f"--working-dir={tmp_path}",
        ]
        assert expected_key in mapping
        assert mapping[expected_key] == tmp_path

    def test_raises_when_stack_hcl_missing(self, tmp_path: Path) -> None:
        """Test that ``apply`` raises when the stack directory has no ``terragrunt.stack.hcl``."""
        mapping = TerragruntStackMapping()

        with pytest.raises(FileNotFoundError, match="'terragrunt.stack.hcl' not found"):
            mapping.apply(tmp_path)


class TestDestroy:
    """Test the ``TerragruntStackMapping.destroy`` method."""

    def test_destroy_specific_stacks(self, tmp_path: Path, mock_subprocess_run: MagicMock) -> None:
        """Test that ``destroy`` destroys only the named stacks."""
        stack_a = _make_stack(tmp_path / "stack-a")
        stack_b = _make_stack(tmp_path / "stack-b")
        mapping = TerragruntStackMapping()
        mapping.apply(stack_a)
        mapping.apply(stack_b)

        mapping.destroy("stack-a")

        destroy_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][0] == "terragrunt" and "destroy" in call.args[0]
        ]
        assert len(destroy_calls) == 1
        assert destroy_calls[0].args[0] == [
            "terragrunt",
            "stack",
            "run",
            "destroy",
            "--non-interactive",
            f"--working-dir={stack_a}",
        ]

    def test_destroy_all_stacks_when_no_names_given(
        self, tmp_path: Path, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``destroy`` destroys every tracked stack when no names are given."""
        stack_a = _make_stack(tmp_path / "stack-a")
        stack_b = _make_stack(tmp_path / "stack-b")
        mapping = TerragruntStackMapping()
        mapping.apply(stack_a)
        mapping.apply(stack_b)

        mapping.destroy()

        destroy_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][0] == "terragrunt" and "destroy" in call.args[0]
        ]
        assert len(destroy_calls) == 2
        working_dirs = {call.args[0][-1] for call in destroy_calls}
        assert working_dirs == {f"--working-dir={stack_a}", f"--working-dir={stack_b}"}


class TestGetModels:
    """Test the ``TerragruntStackMapping.get_models`` method."""

    def test_raises_when_controller_uuid_not_registered(
        self, tmp_path: Path, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``get_models`` raises when a stack's controller UUID is not registered."""
        _make_stack(tmp_path)
        mock_subprocess_run.side_effect = make_terragrunt_dispatch(
            {str(tmp_path): make_terragrunt_stack_output(controller=True)},
            controllers=make_controllers_json(
                "other", uuid="00000000-0000-0000-0000-000000000000"
            ),
        )

        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path)

        with pytest.raises(
            ControllerNotFoundError,
            match=f"Controller with UUID '{STACK_CONTROLLER_UUID}' not found",
        ):
            mapping.get_models()

    def test_models_assumed_on_current_controller(
        self, tmp_path: Path, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``get_models`` builds harnesses on the current controller."""
        _make_stack(tmp_path)
        mock_subprocess_run.side_effect = make_terragrunt_dispatch(
            {str(tmp_path): make_terragrunt_stack_output(controller=False)},
            controllers=make_controllers_json(),
            show_model=make_show_model_json("test-model", NO_CONTROLLER_MODEL_UUID),
        )

        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path)

        result = mapping.get_models()

        assert set(result) == {"test-model"}
        assert result["test-model"].model == "test-controller:test-model"

    def test_models_on_stack_provisioned_controller(
        self, tmp_path: Path, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``get_models`` builds harnesses with a controller provisioned by the stack."""
        _make_stack(tmp_path)
        mock_subprocess_run.side_effect = make_terragrunt_dispatch(
            {str(tmp_path): make_terragrunt_stack_output(controller=True)},
            controllers=make_controllers_json("dev-controller", uuid=STACK_CONTROLLER_UUID),
            show_controller=make_controller_info_json(
                "dev-controller",
                uuid=STACK_CONTROLLER_UUID,
                models={
                    "base": STACK_MODEL_UUID,
                    # A second model on the controller whose UUID does not
                    # appear in the stack output; it must be filtered out.
                    "other": "00000000-0000-0000-0000-000000000000",
                },
            ),
        )

        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path)

        result = mapping.get_models()

        assert set(result) == {"base"}
        assert result["base"].model == "dev-controller:base"

    def test_with_specific_stack_names(
        self, tmp_path: Path, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``get_models`` only loads the output of the requested stacks."""
        stack_a = _make_stack(tmp_path / "stack-a")
        stack_b = _make_stack(tmp_path / "stack-b")
        mock_subprocess_run.side_effect = make_terragrunt_dispatch(
            {
                str(stack_a): make_terragrunt_stack_output(controller=False),
                str(stack_b): make_terragrunt_stack_output(controller=False),
            },
            controllers=make_controllers_json(),
            show_model=make_show_model_json("test-model", NO_CONTROLLER_MODEL_UUID),
        )

        mapping = TerragruntStackMapping()
        mapping.apply(stack_a)
        mapping.apply(stack_b)
        mock_subprocess_run.reset_mock()

        mapping.get_models("stack-a")

        output_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and "output" in call.args[0]
        ]
        assert len(output_calls) == 1
        assert output_calls[0].args[0][-1] == f"--working-dir={stack_a}"


class TestMappingProtocolMethods:
    """Test the mapping protocol methods of ``TerragruntStackMapping``."""

    def test_contains(self, tmp_path: Path, mock_subprocess_run: MagicMock) -> None:
        """Test that ``__contains__`` reports tracked stacks and misses unknown ones."""
        _make_stack(tmp_path)
        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path)

        assert tmp_path.name in mapping
        assert "unknown" not in mapping

    @pytest.mark.parametrize(
        "key",
        [
            pytest.param(1, id="int"),
            pytest.param(None, id="none"),
            pytest.param(("stack",), id="tuple"),
            pytest.param(3.14, id="float"),
        ],
    )
    def test_contains_non_string_key(self, key: object) -> None:
        """Test that ``__contains__`` returns ``False`` for a non-string key."""
        assert key not in TerragruntStackMapping()

    def test_getitem_raises_for_unknown_stack(self) -> None:
        """Test that ``__getitem__`` raises for a stack that is not tracked."""
        mapping = TerragruntStackMapping()

        with pytest.raises(
            TerragruntStackNotFoundError, match="Terragrunt stack 'unknown' not found"
        ):
            mapping["unknown"]

    def test_len_and_iter(self, tmp_path: Path, mock_subprocess_run: MagicMock) -> None:
        """Test that ``len()`` and iteration report the tracked stacks."""
        _make_stack(tmp_path)
        mapping = TerragruntStackMapping()
        mapping.apply(tmp_path)

        assert len(mapping) == 1
        assert list(mapping) == [tmp_path.name]
