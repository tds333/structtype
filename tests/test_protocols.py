import json
import subprocess
import sys
from typing import Protocol, runtime_checkable

import pytest

import structtype
from structtype._core import _json_encode

from .utils import requires_subprocess, unmaterialized_str


def run_isolated_type_error(setup, call, match):
    source = "\n".join(
        [
            "import structtype",
            setup,
            "try:",
            f"    {call}",
            "except TypeError as exc:",
            f"    assert {match!r} in str(exc), str(exc)",
            "else:",
            '    raise AssertionError("expected TypeError")',
            "print('ok')",
        ]
    )
    return subprocess.run(
        [sys.executable, "-c", source],
        capture_output=True,
        text=True,
        check=False,
    )


def external_source(fields, defaults):
    return f"""
class External:
    __struct_fields__ = {fields}
    __struct_defaults__ = {defaults}

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
"""


def run_isolated(setup, expression):
    source = "\n".join(
        [
            "import structtype",
            setup,
            f"result = {expression}",
            "print(repr(result))",
        ]
    )
    return subprocess.run(
        [sys.executable, "-c", source],
        capture_output=True,
        text=True,
        check=False,
    )


@requires_subprocess
def test_set_subclass_iterator_does_not_overflow():
    result = run_isolated(
        """
class BadSet(set):
    def __iter__(self):
        for i in range(100000):
            yield i
""",
        "structtype.StructAdapter(BadSet).struct_dump(BadSet([1]))",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("[")


@requires_subprocess
def test_external_fields_must_be_iterable():
    for call in (
        "struct_dump(External())",
        "struct_dump_json(External())",
        "struct_validate({})",
        "struct_validate_json(b'{}')",
    ):
        result = run_isolated_type_error(
            external_source("1", "()"),
            f"structtype.StructAdapter(External).{call}",
            "__struct_fields__ must be an iterable of str",
        )
        assert result.returncode == 0, result.stderr


def external_attributes(setup):
    source = "\n".join(
        [
            "import structtype",
            setup,
            "value = structtype.StructAdapter(External).struct_validate({'x': 1})",
            "print(value.x, value.y)",
        ]
    )
    return subprocess.run(
        [sys.executable, "-c", source],
        capture_output=True,
        text=True,
        check=False,
    )


@requires_subprocess
def test_external_metadata_may_be_a_list():
    result = external_attributes(external_source("['x', 'y']", "[0]"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1 0"


@requires_subprocess
def test_external_metadata_may_be_a_generator():
    result = external_attributes(
        external_source(
            "(name for name in ('x', 'y'))",
            "(value for value in (0,))",
        )
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1 0"


@requires_subprocess
def test_external_field_names_must_be_strings():
    for method in ("struct_dump", "struct_dump_json"):
        result = run_isolated_type_error(
            external_source("(1,)", "()"),
            f"structtype.StructAdapter(External).{method}(External())",
            "__struct_fields__[0] must be a str",
        )
        assert result.returncode == 0, result.stderr


@requires_subprocess
def test_external_defaults_must_be_iterable():
    for method, payload in (
        ("struct_validate", "{}"),
        ("struct_validate_json", "b'{}'"),
    ):
        result = run_isolated_type_error(
            external_source("('x',)", "1"),
            f"structtype.StructAdapter(External).{method}({payload})",
            "__struct_defaults__ must be an iterable",
        )
        assert result.returncode == 0, result.stderr


@requires_subprocess
def test_external_defaults_cannot_exceed_fields():
    for method, payload in (
        ("struct_validate", "{}"),
        ("struct_validate_json", "b'{}'"),
    ):
        result = run_isolated_type_error(
            external_source("('x',)", "(0, 0)"),
            f"structtype.StructAdapter(External).{method}({payload})",
            "__struct_defaults__ has 2 entries but __struct_fields__ has 1",
        )
        assert result.returncode == 0, result.stderr


def test_valid_external_struct_protocol_still_roundtrips():
    class External:
        __struct_fields__ = ("x", "y")
        __struct_defaults__ = (0,)

        def __init__(self, x, y=0):
            self.x = x
            self.y = y

        def __eq__(self, other):
            return self.x == other.x and self.y == other.y

    adapter = structtype.StructAdapter(External)
    value = adapter.struct_validate({"x": 1})
    assert value == External(1)
    assert adapter.struct_dump(value) == {"x": 1, "y": 0}
    assert adapter.struct_dump_json(value) == b'{"x":1,"y":0}'


def test_external_struct_nonascii_field_name_json():
    key = unmaterialized_str("café")

    class External:
        __struct_fields__ = (key,)
        __struct_defaults__ = ()

        def __getattr__(self, name):
            if name == key:
                return 1
            raise AttributeError(name)

    assert _json_encode(External()) == b'{"caf\xc3\xa9":1}'


def test_external_struct_json_key_is_escaped():
    key = 'a"b\\c\nd'

    class External:
        __struct_fields__ = (key,)
        __struct_defaults__ = ()

        def __getattr__(self, name):
            if name == key:
                return 1
            raise AttributeError(name)

    assert json.loads(_json_encode(External())) == {key: 1}


@runtime_checkable
class HasX(Protocol):
    x: int


class HasXNoRuntime(Protocol):
    x: int


class Point(structtype.Struct):
    x: int


class Holder(structtype.Struct):
    struct_config = structtype.StructConfig(check_types_on_init=True)
    value: HasX


def test_runtime_protocol_duck_typing():
    class NoX(structtype.Struct):
        y: int

    assert isinstance(Point(1), HasX)
    assert not isinstance(NoX(1), HasX)


def test_protocol_field_accepts_struct_instance():
    holder = Holder(value=Point(1))
    assert holder.value.x == 1
    assert holder.struct_dump_json() == b'{"value":{"x":1}}'


def test_protocol_field_rejects_non_matching_value():
    class NotHasX:
        pass

    with pytest.raises(
        structtype.ValidationError, match=r"Expected `HasX`, got `NotHasX`"
    ):
        Holder(value=NotHasX())


def test_protocol_field_cannot_decode_from_dict():
    with pytest.raises(structtype.ValidationError, match=r"Expected `HasX`, got `dict`"):
        Holder.struct_validate_json(b'{"value":{"x":1}}')


def test_struct_adapter_accepts_duck_typed_instance():
    adapter = structtype.StructAdapter(HasX)
    point = Point(1)
    assert adapter.struct_validate(point) is point
    with pytest.raises(structtype.ValidationError, match=r"Expected `HasX`, got `dict`"):
        adapter.struct_validate({"x": 1})


def test_non_runtime_protocol_field_requires_runtime_checkable():
    class HolderNoRuntime(structtype.Struct):
        struct_config = structtype.StructConfig(check_types_on_init=True)
        value: HasXNoRuntime

    with pytest.raises(TypeError, match="runtime_checkable"):
        HolderNoRuntime(value=Point(1))


def test_struct_and_protocol_inheritance_is_unsupported():
    with pytest.raises(TypeError, match="metaclass conflict"):

        class Both(structtype.Struct, HasX):
            pass
