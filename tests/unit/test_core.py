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

"""Unit tests for the core utilities in ``_core.py``."""

import pytest

# ruff: disable[SLF001]
from pytest_jubilant_bdd._core import stack

# ruff: enable[SLF001]


class TestStack:
    """Test the ``stack`` data structure."""

    def test_push(self) -> None:
        """Test that ``push`` adds values onto the top of the stack."""
        stack_int = stack[int]()

        stack_int.push(1)

        assert len(stack_int) == 1
        assert stack_int.peek() == 1

        stack_int.push(2)

        assert len(stack_int) == 2
        # The most recently pushed value sits on top of the stack.
        assert stack_int.peek() == 2

    def test_pop(self) -> None:
        """Test that ``pop`` removes and returns values in LIFO order."""
        stack_int = stack[int]([1, 2, 3])

        assert stack_int.pop() == 3
        assert stack_int.pop() == 2
        assert stack_int.pop() == 1
        assert stack_int.is_empty()

    def test_peek(self) -> None:
        """Test that ``peek`` returns the top value without removing it."""
        stack_int = stack[int]([1, 2, 3])

        assert stack_int.peek() == 3
        # Peeking is non-destructive: the stack is unchanged.
        assert len(stack_int) == 3
        assert stack_int.peek() == 3

    def test_is_empty(self) -> None:
        """Test that ``is_empty`` reflects whether the stack holds any values."""
        stack_int = stack[int]()

        assert stack_int.is_empty()

        stack_int.push(1)

        assert not stack_int.is_empty()

        _ = stack_int.pop()

        assert stack_int.is_empty()

    def test_len(self) -> None:
        """Test that ``len()`` returns the number of values in the stack."""
        stack_int = stack[int]()

        assert len(stack_int) == 0

        stack_int.push(1)
        stack_int.push(2)

        assert len(stack_int) == 2

        _ = stack_int.pop()

        assert len(stack_int) == 1

    def test_init_from_iterable(self) -> None:
        """Test that ``stack`` can be initialized from an iterable, preserving order."""
        stack_int = stack[int]([1, 2, 3])

        assert len(stack_int) == 3
        # The last iterable element sits on top of the stack.
        assert stack_int.peek() == 3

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
