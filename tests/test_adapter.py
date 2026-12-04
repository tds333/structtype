import datetime
import decimal
import enum
import ipaddress
import pathlib
import sys
import uuid
from collections import UserDict
from typing import (
    Annotated,
    Any,
    Final,
    NewType,
    NotRequired,
    Required,
    TypedDict,
)

import pytest

import structtype
from structtype._core import _json_decode, _validate
from structtype import (
    ALL_BUILTIN_TYPES,
    Constraint,
    Field,
    NumericConstraint,
    Serializer,
    Struct,
    StructAdapter,
    StructConfig,
    ValidationError,
)

from .utils import temp_module


def test_adapter_rejects_constraint_for_wrong_type():
    with pytest.raises(TypeError):
        StructAdapter(Annotated[list[int], structtype.StrConstraint(min_length=1)])


def test_validate_json_simple():
    ta = StructAdapter(int)
    assert ta.struct_validate_json(b"42") == 42


def test_validate_json_generic():
    ta = StructAdapter(list[int])
    assert ta.struct_validate_json(b"[1, 2, 3]") == [1, 2, 3]


def test_validate_json_constrained():
    ta = StructAdapter(Annotated[int, NumericConstraint(ge=0)])
    assert ta.struct_validate_json(b"42") == 42


def test_adapter_rejects_constraint_on_optional():
    with pytest.raises(TypeError, match="concrete type"):
        StructAdapter(Annotated[int | None, NumericConstraint(ge=0)])


def test_adapter_rejects_constraint_on_union():
    with pytest.raises(TypeError, match="concrete type"):
        StructAdapter(Annotated[int | str, Constraint(lambda v: None)])


def test_adapter_rejects_constraint_on_optional_nested():
    with pytest.raises(TypeError, match="concrete type"):
        StructAdapter(list[Annotated[int | None, NumericConstraint(ge=0)]])


def test_adapter_rejects_constraint_on_optional_through_newtype():
    T = NewType("T", Annotated[int | None, NumericConstraint(ge=0)])
    with pytest.raises(TypeError, match="concrete type"):
        StructAdapter(T)


def test_adapter_rejects_constraint_on_optional_through_type_alias():
    if sys.version_info < (3, 12):
        pytest.skip("TypeAliasType requires Python 3.12+")
    from typing import TypeAliasType

    T = TypeAliasType("T", Annotated[int | None, NumericConstraint(ge=0)])
    with pytest.raises(TypeError, match="concrete type"):
        StructAdapter(T)


def test_adapter_validates_constraint_through_type_alias():
    if sys.version_info < (3, 12):
        pytest.skip("TypeAliasType requires Python 3.12+")
    from typing import TypeAliasType

    T = TypeAliasType("T", Annotated[int, NumericConstraint(ge=0)])
    ta = StructAdapter(T)
    assert ta.struct_validate(5) == 5
    with pytest.raises(ValidationError):
        ta.struct_validate(-1)


def test_adapter_typeddict_annotated_required():
    class Example(TypedDict):
        x: Annotated[NotRequired[int], Field(title="X")]
        y: Annotated[Required[int], Field(title="Y")]

    ta = StructAdapter(Example)
    assert ta.struct_validate_json(b'{"y": 1}') == {"y": 1}
    with pytest.raises(ValidationError, match="missing required field `y`"):
        ta.struct_validate_json(b"{}")


def test_adapter_typeddict_annotated_required_constraint():
    class Example(TypedDict):
        x: Annotated[Required[int], NumericConstraint(ge=0)]

    ta = StructAdapter(Example)
    assert ta.struct_validate({"x": 0}) == {"x": 0}
    with pytest.raises(ValidationError, match="Expected `int` >= 0"):
        ta.struct_validate({"x": -1})


def test_adapter_generic_typeddict_subclass_keeps_type_argument():
    source = """
    from typing import Generic, TypedDict, TypeVar
    L = TypeVar("L")

    class Base(TypedDict, Generic[L]):
        b: L

    class Sub(Base[int]):
        n: str
    """
    with temp_module(source) as mod:
        ta = StructAdapter(mod.Sub)
        assert ta.struct_validate({"b": 1, "n": "a"}) == {"b": 1, "n": "a"}
        with pytest.raises(ValidationError):
            ta.struct_validate({"b": "not an int", "n": "a"})


def test_adapter_pep695_typeddict_subclass_resolves_type_argument():
    if sys.version_info < (3, 12):
        pytest.skip("TypeAliasType requires Python 3.12+")
    source = """
    from __future__ import annotations
    from typing import TypedDict

    class Base[Q](TypedDict):
        b: Q

    class Sub(Base[int]):
        n: str
    """
    with temp_module(source) as mod:
        ta = StructAdapter(mod.Sub)
        assert ta.struct_validate({"b": 1, "n": "a"}) == {"b": 1, "n": "a"}
        with pytest.raises(ValidationError):
            ta.struct_validate({"b": "not an int", "n": "a"})


def test_adapter_allows_constraint_on_member_optional():
    ta = StructAdapter(Annotated[int, NumericConstraint(ge=0)] | None)
    assert ta.struct_validate(5) == 5
    assert ta.struct_validate(None) is None
    assert ta.struct_validate_json(b"5") == 5
    with pytest.raises(ValidationError):
        ta.struct_validate(-1)


def test_validate_json_tagged_union():
    class Cat(Struct):
        struct_config = StructConfig(tag="cat", tag_field="type")
        meow: str

    class Dog(Struct):
        struct_config = StructConfig(tag="dog", tag_field="type")
        bark: str

    ta = StructAdapter(Cat | Dog)
    cat = ta.struct_validate_json(b'{"type":"cat","meow":"hello"}')
    assert isinstance(cat, Cat)
    assert cat.meow == "hello"

    dog = ta.struct_validate_json(b'{"type":"dog","bark":"woof"}')
    assert isinstance(dog, Dog)
    assert dog.bark == "woof"


def test_dump_json():
    ta = StructAdapter(list[int])
    assert ta.struct_dump_json([1, 2, 3]) == b"[1,2,3]"


def test_dump_json_tagged():
    class Cat(Struct):
        struct_config = StructConfig(tag="cat", tag_field="type")
        meow: str

    ta = StructAdapter(Cat)
    assert ta.struct_dump_json(Cat(meow="hi")) == b'{"type":"cat","meow":"hi"}'


def test_validate_python_struct():
    class Point(Struct):
        x: int
        y: int

    ta = StructAdapter(Point)
    result = ta.struct_validate({"x": 1, "y": 2})
    assert isinstance(result, Point)
    assert result.x == 1
    assert result.y == 2


def test_validate_python_generic():
    ta = StructAdapter(list[int])
    assert ta.struct_validate([1, 2, 3]) == [1, 2, 3]


def test_validate_python_constrained():
    ta = StructAdapter(Annotated[int, NumericConstraint(ge=0)])
    assert ta.struct_validate(5) == 5


@pytest.mark.parametrize("strict", [True, False])
def test_float_from_int_out_of_range(strict):
    ta = StructAdapter(float)
    big = 10**400
    with pytest.raises(ValidationError, match="Number out of range"):
        ta.struct_validate(big, strict=strict)
    with pytest.raises(ValidationError, match="Number out of range"):
        ta.struct_validate(-big, strict=strict)

    ta_map = StructAdapter(dict[str, float])
    with pytest.raises(ValidationError, match=r"Number out of range.*\['x'\]"):
        ta_map.struct_validate({"x": big}, strict=strict)


def test_dump_python_struct():
    class Point(Struct):
        x: int
        y: int

    ta = StructAdapter(Point)
    result = ta.struct_dump(Point(x=1, y=2))
    assert result == {"x": 1, "y": 2}


def test_dump_python_non_struct():
    ta = StructAdapter(int)
    assert ta.struct_dump(42) == 42


def test_dump_builtin_types():
    """struct_dump with builtin_types=ALL_BUILTIN_TYPES preserves native types."""

    class Color(enum.Enum):
        RED = 1
        GREEN = 2

    class Obj(Struct):
        ts: datetime.datetime
        d: datetime.date
        t: datetime.time
        td: datetime.timedelta
        b: bytes
        u: uuid.UUID
        dc: decimal.Decimal
        p: pathlib.Path
        ip4: ipaddress.IPv4Address
        ip6: ipaddress.IPv6Address
        color: Color

    obj = Obj(
        ts=datetime.datetime(2024, 1, 15, 10, 30),
        d=datetime.date(2024, 1, 15),
        t=datetime.time(10, 30),
        td=datetime.timedelta(days=1),
        b=b"hello",
        u=uuid.UUID("12345678-1234-5678-1234-567812345678"),
        dc=decimal.Decimal("3.14"),
        p=pathlib.Path("/tmp/a"),
        ip4=ipaddress.IPv4Address("1.2.3.4"),
        ip6=ipaddress.IPv6Address("::1"),
        color=Color.RED,
    )

    # Default: JSON-compatible (all converted to strings/basic types)
    r = obj.struct_dump()
    assert isinstance(r["ts"], str)
    assert isinstance(r["d"], str)
    assert isinstance(r["t"], str)
    assert isinstance(r["td"], str)
    assert isinstance(r["b"], str)
    assert isinstance(r["u"], str)
    assert isinstance(r["dc"], str)
    assert isinstance(r["p"], str)
    assert isinstance(r["ip4"], str)
    assert isinstance(r["ip6"], str)
    assert isinstance(r["color"], int)

    # ALL_BUILTIN_TYPES: native types preserved
    r = obj.struct_dump(builtin_types=ALL_BUILTIN_TYPES)
    assert isinstance(r["ts"], datetime.datetime)
    assert isinstance(r["d"], datetime.date)
    assert isinstance(r["t"], datetime.time)
    assert isinstance(r["td"], datetime.timedelta)
    assert isinstance(r["b"], bytes)
    assert isinstance(r["u"], uuid.UUID)
    assert isinstance(r["dc"], decimal.Decimal)
    assert isinstance(r["p"], pathlib.Path)
    assert isinstance(r["ip4"], ipaddress.IPv4Address)
    assert isinstance(r["ip6"], ipaddress.IPv6Address)
    assert isinstance(r["color"], Color)

    # Selective passthrough: only Color
    r = obj.struct_dump(builtin_types=[Color])
    assert isinstance(r["ts"], str)
    assert isinstance(r["b"], str)
    assert isinstance(r["color"], Color)


def test_dump_builtin_types_str_keys_convert_dict_keys():
    # With str_keys, a dict key must become a str even when its type is listed
    # in builtin_types.
    class Obj(Struct):
        x: dict[datetime.datetime, int]

    obj = Obj({datetime.datetime(2024, 1, 1): 1})
    r = obj.struct_dump(str_keys=True, builtin_types=[datetime.datetime])
    assert r == {"x": {"2024-01-01T00:00:00": 1}}


def test_validate_unhashable_set_item():
    ta = StructAdapter(set[list[int]])
    with pytest.raises(ValidationError, match="hashable"):
        ta.struct_validate([[1]])


def test_validate_unhashable_converted_dict_key():
    class Custom:
        pass

    Key = Annotated[Custom, Serializer(load=lambda value: [value])]
    with pytest.raises(ValidationError, match="hashable"):
        _validate({1: 1}, dict[Key, int])


def test_decode_json_unhashable_converted_dict_key():
    class Custom:
        pass

    Key = Annotated[Custom, Serializer(load=lambda value: [value])]
    with pytest.raises(ValidationError, match="hashable"):
        _json_decode(b'{"a": 1}', type=dict[Key, int])


@pytest.mark.parametrize(
    "key_type, text, expected",
    [
        (datetime.date, "2024-01-15", datetime.date(2024, 1, 15)),
        (
            datetime.datetime,
            "2024-01-15T10:30:00",
            datetime.datetime(2024, 1, 15, 10, 30),
        ),
        (datetime.time, "10:30:00", datetime.time(10, 30)),
        (datetime.timedelta, "P1D", datetime.timedelta(days=1)),
        (
            uuid.UUID,
            "12345678-1234-5678-1234-567812345678",
            uuid.UUID("12345678-1234-5678-1234-567812345678"),
        ),
        (pathlib.Path, "/tmp/a", pathlib.Path("/tmp/a")),
        (
            ipaddress.IPv4Address,
            "1.2.3.4",
            ipaddress.IPv4Address("1.2.3.4"),
        ),
        (bytes, "YWJj", b"abc"),
    ],
)
def test_validate_builtin_types_str_keys_parse_dict_keys(key_type, text, expected):
    # With str_keys, a key encoded as a str must still be parsed even when its
    # type is listed in builtin_types.
    out = _validate(
        {text: 1},
        dict[key_type, int],
        str_keys=True,
        builtin_types=[key_type],
    )
    assert out == {expected: 1}


def test_json_schema():
    assert structtype.json_schema(int) == {"type": "integer"}


def test_json_schema_constrained():
    assert structtype.json_schema(Annotated[int, NumericConstraint(ge=0)]) == {
        "type": "integer",
        "minimum": 0,
    }


def test_json_schema_ref_template():
    class Inner(Struct):
        x: int

    class Outer(Struct):
        inner: Inner

    result = structtype.json_schema(Outer, ref_template="#/components/{name}")
    assert result["$ref"] == "#/components/Outer"
    assert result["$defs"]["Outer"]["properties"]["inner"] == {
        "$ref": "#/components/Inner"
    }


def test_roundtrip_json():
    class Cat(Struct):
        struct_config = StructConfig(tag="cat", tag_field="type")
        meow: str

    class Dog(Struct):
        struct_config = StructConfig(tag="dog", tag_field="type")
        bark: str

    ta = StructAdapter(Cat | Dog)
    data = b'{"type":"dog","bark":"woof"}'
    assert ta.struct_dump_json(ta.struct_validate_json(data)) == data


def test_roundtrip_python():
    class Point(Struct):
        x: int
        y: int

    ta = StructAdapter(Point)
    obj = ta.struct_validate({"x": 1, "y": 2})
    assert ta.struct_dump(obj) == {"x": 1, "y": 2}


def test_dump_builtin_types_not_iterable():
    class Obj(Struct):
        x: int

    obj = Obj(x=1)
    with pytest.raises(TypeError, match="builtin_types must be an iterable"):
        obj.struct_dump(builtin_types=42)


def test_dump_builtin_types_non_type():
    class Obj(Struct):
        x: int

    obj = Obj(x=1)
    with pytest.raises(TypeError, match="builtin_types must be an iterable"):
        obj.struct_dump(builtin_types=[42])


def test_dump_builtin_types_unsupported():
    class Obj(Struct):
        x: int

    obj = Obj(x=1)
    with pytest.raises(TypeError, match="must be an iterable of types"):
        obj.struct_dump(builtin_types=42)


def test_dump_builtin_types_empty():
    class Obj(Struct):
        ts: datetime.datetime

    obj = Obj(ts=datetime.datetime(2024, 1, 15))
    r = obj.struct_dump(builtin_types=[])
    assert isinstance(r["ts"], str)


def test_dump_builtin_types_bytes_only():
    class Obj(Struct):
        b: bytes
        ts: datetime.datetime

    obj = Obj(b=b"hello", ts=datetime.datetime(2024, 1, 15))
    r = obj.struct_dump(builtin_types=[bytes])
    assert isinstance(r["b"], bytes)
    assert isinstance(r["ts"], str)


def test_dump_adapter_builtin_types():
    class Color(enum.Enum):
        RED = 1

    class Obj(Struct):
        color: Color

    obj = Obj(color=Color.RED)
    ta = StructAdapter(Obj)
    r = ta.struct_dump(obj, builtin_types=[Color])
    assert isinstance(r["color"], Color)


def test_dump_builtin_types_nested():
    class Inner(Struct):
        ts: datetime.datetime

    class Outer(Struct):
        inner: Inner

    obj = Outer(inner=Inner(ts=datetime.datetime(2024, 1, 15)))
    r = obj.struct_dump(builtin_types=ALL_BUILTIN_TYPES)
    assert isinstance(r["inner"], dict)
    assert isinstance(r["inner"]["ts"], datetime.datetime)


def test_adapter_rejects_codec_annotation():
    def dump(c):
        return (c.real, c.imag)

    def validate(obj):
        return complex(obj[0], obj[1])

    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(Annotated[complex, Serializer(dump=dump)])
    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(Annotated[complex, Serializer(load=validate)])
    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(list[Annotated[complex, Serializer(load=validate, dump=dump)]])


def test_adapter_rejects_newtype_wrapped_codec():
    def dump(c):
        return (c.real, c.imag)

    T = NewType("T", Annotated[complex, Serializer(dump=dump)])
    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(T)


def test_adapter_rejects_final_wrapped_codec():
    def dump(c):
        return (c.real, c.imag)

    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(Final[Annotated[complex, Serializer(dump=dump)]])


def test_adapter_rejects_type_alias_wrapped_codec():
    if sys.version_info < (3, 12):
        pytest.skip("TypeAliasType requires Python 3.12+")
    from typing import TypeAliasType

    def dump(c):
        return (c.real, c.imag)

    def validate(obj):
        return complex(obj[0], obj[1])

    C = TypeAliasType("C", Annotated[complex, Serializer(load=validate, dump=dump)])
    with pytest.raises(TypeError, match="not supported on StructAdapter"):
        StructAdapter(C)


def test_adapter_newtype_constraint_only_accepted():
    NT = NewType("NT", Annotated[int, NumericConstraint(gt=0)])
    ta = StructAdapter(NT)
    assert ta.struct_validate_json(b"42") == 42


def test_adapter_rejects_hooks():
    ta = StructAdapter(int)
    with pytest.raises(TypeError):
        ta.struct_validate_json(b"1", dec_hook=str)
    with pytest.raises(TypeError):
        ta.struct_dump_json(1, enc_hook=str)


def test_adapter_protocol_roundtrip():
    class Point:
        def __init__(self, x, y):
            self.x = x
            self.y = y

        def __eq__(self, other):
            return (self.x, self.y) == (other.x, other.y)

        def struct_dump(self):
            return {"x": self.x, "y": self.y}

        @classmethod
        def struct_validate(cls, obj):
            return cls(obj["x"], obj["y"])

    ta = StructAdapter(Point)
    buf = ta.struct_dump_json(Point(1, 2))
    assert buf == b'{"x":1,"y":2}'
    assert ta.struct_validate_json(buf) == Point(1, 2)
    assert ta.struct_dump(Point(3, 4)) == {"x": 3, "y": 4}
    assert ta.struct_validate({"x": 3, "y": 4}) == Point(3, 4)


# ------------------------------------------------------------------
# Coverage: dataclass with InitVar field → TypeError
# ------------------------------------------------------------------
from dataclasses import InitVar
from dataclasses import dataclass as _dc


@_dc
class _DCInit:
    x: int
    post: InitVar[int] = 0


def test_initvar_rejected():
    class _SInit(Struct):
        d: _DCInit

    with pytest.raises(TypeError, match="InitVar"):
        _SInit.struct_validate({"d": {"x": 1}})


# ------------------------------------------------------------------
# Coverage: dataclass inheriting parametrised Mapping generic
# (_utils.py:120 — builtin-generic scope branch)
# ------------------------------------------------------------------
from collections.abc import Mapping
from typing import Generic, TypeVar

_T = TypeVar("T")


class _MBase(Mapping[str, _T], Generic[_T]):
    def __init__(self, d=None):
        self._d = dict(d or {})

    def __getitem__(self, k):
        return self._d[k]

    def __iter__(self):
        return iter(self._d)

    def __len__(self):
        return len(self._d)


@_dc
class _DCM(_MBase[int]):
    extra: int = 0


def test_dc_inherits_mapping_generic():
    from structtype._utils import get_class_annotations

    hints = get_class_annotations(_DCM)
    assert "extra" in hints


# ------------------------------------------------------------------
# Coverage: TypedDict with Required/NotRequired via typing_extensions
# (_utils.py:244-249)
# ------------------------------------------------------------------


def _make_td_classes(te):
    class TDWrappers(te.TypedDict):
        a: int
        b: te.NotRequired[str]

    class TDRRequired(te.TypedDict, total=False):
        x: float
        y: te.Required[int]

    return TDWrappers, TDRRequired


def test_typeddict_notrequired():
    te = pytest.importorskip("typing_extensions")
    TDWrappers, _ = _make_td_classes(te)

    class STDW(Struct):
        t: TDWrappers

    result = STDW.struct_validate({"t": {"a": 1}})
    assert result.t == {"a": 1}


def test_typeddict_required_wrapper():
    te = pytest.importorskip("typing_extensions")
    _, TDRRequired = _make_td_classes(te)

    class STDR(Struct):
        t: TDRRequired

    result = STDR.struct_validate({"t": {"y": 2}})
    assert result.t == {"y": 2}


def test_typeddict_total_false_info():
    from structtype._inspect import type_info

    te = pytest.importorskip("typing_extensions")
    _, TDRRequired = _make_td_classes(te)

    ti = type_info(TDRRequired)
    assert "x" in {f.name for f in ti.fields}
    assert "y" in {f.name for f in ti.fields}


class TestStructAdapterAny:
    def test_dump_json_any(self):
        codec = StructAdapter(Any)
        assert codec.struct_dump_json({"a": 1}) == b'{"a":1}'

    def test_dump_json_nested(self):
        codec = StructAdapter(Any)
        assert (
            codec.struct_dump_json([1, [2, 3], {"a": True}]) == b'[1,[2,3],{"a":true}]'
        )

    def test_validate_json_any(self):
        codec = StructAdapter(Any)
        assert codec.struct_validate_json(b'{"a": 1}') == {"a": 1}

    def test_validate_json_list(self):
        codec = StructAdapter(Any)
        assert codec.struct_validate_json(b"[1, 2, 3]") == [1, 2, 3]

    def test_validate_json_primitives(self):
        codec = StructAdapter(Any)
        assert codec.struct_validate_json(b'"hello"') == "hello"
        assert codec.struct_validate_json(b"42") == 42
        assert codec.struct_validate_json(b"true") is True
        assert codec.struct_validate_json(b"null") is None

    def test_roundtrip_any(self):
        codec = StructAdapter(Any)
        obj = {"key": [1, None, True], "nested": {"x": "y"}}
        encoded = codec.struct_dump_json(obj)
        assert codec.struct_validate_json(encoded) == obj

    def test_dump_json_sort_keys(self):
        codec = StructAdapter(Any)
        result = codec.struct_dump_json({"b": 2, "a": 1}, sort_keys=True)
        assert result == b'{"a":1,"b":2}'


# ------------------------------------------------------------------
# Decoder caching tests
# ------------------------------------------------------------------


class TestDecoderCaching:
    def test_decoder_cached_across_calls(self):
        from structtype._adapter import _JSONDecoder

        call_count = 0
        OriginalDecoder = _JSONDecoder

        class CountingDecoder:
            def __init__(self, *args, **kwargs):
                nonlocal call_count
                call_count += 1
                self._inner = OriginalDecoder(*args, **kwargs)

            def decode(self, buf):
                return self._inner.decode(buf)

        import structtype._adapter as mod

        orig = mod._JSONDecoder
        mod._JSONDecoder = CountingDecoder
        try:
            ta = StructAdapter(list[int])
            assert call_count == 0
            ta.struct_validate_json(b"[1, 2]")
            assert call_count == 1
            ta.struct_validate_json(b"[3, 4]")
            assert call_count == 1
            ta.struct_validate_json(b"[5]", strict=True)
            assert call_count == 1
        finally:
            mod._JSONDecoder = orig

    def test_strict_modes_cached_independently(self):
        from structtype._adapter import _JSONDecoder

        call_count = 0
        OriginalDecoder = _JSONDecoder

        class CountingDecoder:
            def __init__(self, *args, **kwargs):
                nonlocal call_count
                call_count += 1
                self._inner = OriginalDecoder(*args, **kwargs)

            def decode(self, buf):
                return self._inner.decode(buf)

        import structtype._adapter as mod

        orig = mod._JSONDecoder
        mod._JSONDecoder = CountingDecoder
        try:
            ta = StructAdapter(int)
            ta.struct_validate_json(b"1", strict=True)
            assert call_count == 1
            ta.struct_validate_json(b'"2"', strict=False)
            assert call_count == 2
            ta.struct_validate_json(b"3", strict=True)
            assert call_count == 2
            ta.struct_validate_json(b'"4"', strict=False)
            assert call_count == 2
        finally:
            mod._JSONDecoder = orig

    def test_cached_decoder_gives_same_results(self):
        ta = StructAdapter(list[int])
        assert ta.struct_validate_json(b"[1, 2, 3]") == [1, 2, 3]
        assert ta.struct_validate_json(b"[4, 5, 6]") == [4, 5, 6]

    def test_cached_decoder_coercion_loose(self):
        ta = StructAdapter(int)
        assert ta.struct_validate_json(b'"5"', strict=False) == 5
        assert ta.struct_validate_json(b"5", strict=True) == 5

    def test_cached_decoder_constraint_enforced(self):
        ta = StructAdapter(Annotated[int, NumericConstraint(ge=0)])
        assert ta.struct_validate_json(b"5") == 5
        with pytest.raises(structtype.ValidationError):
            ta.struct_validate_json(b"-1")

    def test_struct_adapter_subclass_works(self):
        class MyAdapter(StructAdapter):
            pass

        ta = MyAdapter(list[int])
        assert ta.struct_validate_json(b"[1, 2]") == [1, 2]
        assert hasattr(ta, "_decoder_strict")
        assert hasattr(ta, "_decoder_loose")
        assert ta._decoder_strict is not None
        assert ta._decoder_loose is None

    def test_no_slot_conflict_with_subclass(self):
        class MyAdapter(StructAdapter):
            pass

        ta = MyAdapter(int)
        assert ta.struct_validate_json(b"1") == 1
        assert ta.struct_validate_json(b'"2"', strict=False) == 2

    def test_any_type_cached(self):
        ta = StructAdapter(Any)
        assert ta.struct_validate_json(b'{"a": 1}') == {"a": 1}
        assert ta.struct_validate_json(b"[1, 2]") == [1, 2]
        assert ta._decoder_strict is not None
        assert ta._decoder_loose is None


class TestDictDuckMapping:
    @pytest.mark.parametrize("strict", [True, False])
    def test_getitem_without_keys_raises_validation_error(self, strict):
        class Table:
            def __getitem__(self, key):
                pytest.fail("Should not access non-mapping items")

        ta = StructAdapter(dict[str, int])
        with pytest.raises(
            ValidationError, match=r"Expected .*got `Table`"
        ):
            ta.struct_validate(Table(), strict=strict)

    @pytest.mark.parametrize(
        "keys_type",
        [
            list,
            tuple,
            iter,
            lambda keys: dict.fromkeys(keys).keys(),
            lambda keys: UserDict.fromkeys(keys).keys(),
        ],
    )
    def test_duck_mapping_converts(self, keys_type):
        class DuckMapping:
            def keys(self):
                return keys_type(["x", "y", "x"])

            def __getitem__(self, key):
                return {"x": 1, "y": 2}[key]

        ta = StructAdapter(dict[str, float])
        assert ta.struct_validate(DuckMapping()) == {"x": 1.0, "y": 2.0}

    def test_keys_property_error_propagates(self):
        class BadMapping:
            @property
            def keys(self):
                raise RuntimeError("boom")

            def __getitem__(self, key):
                pytest.fail("Should not access items when keys lookup fails")

        with pytest.raises(RuntimeError, match="boom"):
            StructAdapter(dict).struct_validate(BadMapping())

    def test_keys_call_error_propagates(self):
        class BadMapping:
            def keys(self):
                raise RuntimeError("boom")

            def __getitem__(self, key):
                pytest.fail("Should not access items when keys call fails")

        with pytest.raises(RuntimeError, match="boom"):
            StructAdapter(dict).struct_validate(BadMapping())

    def test_getitem_error_propagates(self):
        class BadMapping:
            def keys(self):
                return ["x"]

            def __getitem__(self, key):
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            StructAdapter(dict).struct_validate(BadMapping())

    def test_keys_not_callable_propagates(self):
        class BadMapping:
            keys = None

            def __getitem__(self, key):
                return 1

        with pytest.raises(TypeError, match="not callable"):
            StructAdapter(dict).struct_validate(BadMapping())


def test_adapter_from_attributes_non_dict():
    class Ex(Struct):
        x: Annotated[int, Field(alias="xx")]

    adapter = StructAdapter(Ex)

    class AliasOnly:
        xx = 4

    class PythonNameOnly:
        x = 5

    class Both:
        x = 6
        xx = 7

    assert adapter.struct_validate(AliasOnly(), from_attributes=True) == Ex(4)
    assert adapter.struct_validate(PythonNameOnly(), from_attributes=True) == Ex(5)
    # For non-dict objects the Python field name is tried first and wins.
    assert adapter.struct_validate(Both(), from_attributes=True) == Ex(6)
    assert adapter.struct_validate({"xx": 1}, from_attributes=True) == Ex(1)
    with pytest.raises(ValidationError, match="missing required field `xx`"):
        adapter.struct_validate({"x": 1}, from_attributes=True)

    class Two(Struct):
        a: Annotated[int, Field(alias="aa")]
        b: Annotated[int, Field(alias="bb")]

    class AllAliases:
        aa = 1
        bb = 2

    class MixedFirstAlias:
        aa = 1
        b = 2

    two = StructAdapter(Two)
    assert two.struct_validate(AllAliases(), from_attributes=True) == Two(1, 2)
    # The first match locks in one naming scheme for all remaining fields.
    with pytest.raises(ValidationError, match="missing required field `bb`"):
        two.struct_validate(MixedFirstAlias(), from_attributes=True)
