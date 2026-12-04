import datetime
import decimal
import enum
import ipaddress
import json
import pathlib
import sys
import typing
import uuid
from base64 import b64encode
from collections import namedtuple
from dataclasses import dataclass, field
from typing import (
    Annotated,
    Any,
    Dict,
    FrozenSet,
    Generic,
    List,
    Literal,
    NamedTuple,
    NewType,
    NotRequired,
    Optional,
    Required,
    Set,
    Tuple,
    TypedDict,
    TypeVar,
    Union,
)

import pytest

import structtype
from structtype import (
    BytesConstraint,
    CollectionConstraint,
    Factory,
    Field,
    NumericConstraint,
    StrConstraint,
    Struct,
    StructConfig,
    TimezoneConstraint,
)
from structtype._json_schema import json_schema as make_schema, json_schema_components, json_schema_dump

from .utils import py315_or_later_only, temp_module

if sys.version_info >= (3, 15):
    # This is needed for `ruff` to recognize `frozendict` name
    # and to not raise `F821`:
    from builtins import frozendict

T = TypeVar("T")


def test_any():
    assert make_schema(Any) == {}


def test_custom():
    with pytest.raises(TypeError, match="Generating JSON schema for custom types"):
        assert make_schema(complex)

    schema = {"type": "string", "format": "complex"}

    assert make_schema(Annotated[complex, Field(json_schema_extra=schema)]) == schema


def test_custom_schema_hook():
    schema = {"type": "string", "format": "complex"}

    def schema_hook(cls):
        if cls is complex:
            return schema
        raise NotImplementedError

    assert make_schema(complex, schema_hook=schema_hook) == schema
    assert make_schema(
        Annotated[complex, Field(json_schema_extra={"title": "A complex field"})],
        schema_hook=schema_hook,
    ) == {**schema, "title": "A complex field"}

    with pytest.raises(TypeError, match="Generating JSON schema for custom types"):
        make_schema(slice, schema_hook=schema_hook)


def test_none():
    assert make_schema(None) == {"type": "null"}


def test_bool():
    assert make_schema(bool) == {"type": "boolean"}


def test_int():
    assert make_schema(int) == {"type": "integer"}


def test_float():
    assert make_schema(float) == {"type": "number"}


def test_string():
    assert make_schema(str) == {"type": "string"}


@pytest.mark.parametrize("typ", [bytes, bytearray, memoryview])
def test_binary(typ):
    assert make_schema(typ) == {
        "type": "string",
        "contentEncoding": "base64",
    }


@pytest.mark.parametrize(
    "annot, extra",
    [
        (None, {}),
        (TimezoneConstraint(tz=True), {"format": "date-time"}),
        (TimezoneConstraint(tz=False), {}),
    ],
)
def test_datetime(annot, extra):
    typ = datetime.datetime
    if annot is not None:
        typ = Annotated[typ, annot]
    assert make_schema(typ) == {"type": "string", **extra}


@pytest.mark.parametrize(
    "annot, extra",
    [
        (None, {}),
        (TimezoneConstraint(tz=True), {"format": "time"}),
        (TimezoneConstraint(tz=False), {"format": "partial-time"}),
    ],
)
def test_time(annot, extra):
    typ = datetime.time
    if annot is not None:
        typ = Annotated[typ, annot]
    assert make_schema(typ) == {"type": "string", **extra}


def test_date():
    assert make_schema(datetime.date) == {
        "type": "string",
        "format": "date",
    }


def test_timedelta():
    assert make_schema(datetime.timedelta) == {
        "type": "string",
        "format": "duration",
    }


def test_uuid():
    assert make_schema(uuid.UUID) == {
        "type": "string",
        "format": "uuid",
    }


def test_decimal():
    assert make_schema(decimal.Decimal) == {
        "type": "string",
        "format": "decimal",
    }


def test_path():
    assert make_schema(pathlib.Path) == {
        "type": "string",
        "format": "path",
    }


def test_ipv4_address():
    assert make_schema(ipaddress.IPv4Address) == {
        "type": "string",
        "format": "ipv4",
    }


def test_ipv6_address():
    assert make_schema(ipaddress.IPv6Address) == {
        "type": "string",
        "format": "ipv6",
    }


def test_newtype():
    UserId = NewType("UserId", str)
    assert make_schema(UserId) == {"type": "string"}
    assert make_schema(Annotated[UserId, StrConstraint(max_length=10)]) == {
        "type": "string",
        "maxLength": 10,
    }


@pytest.mark.parametrize("typ", [list, tuple, List, Tuple])
def test_sequence_any(typ):
    assert make_schema(typ) == {"type": "array"}


@pytest.mark.parametrize("cls", [list, tuple, List, Tuple])
def test_sequence_typed(cls):
    args = (int, ...) if cls in (tuple, Tuple) else int
    typ = cls[args]
    assert make_schema(typ) == {"type": "array", "items": {"type": "integer"}}


@pytest.mark.parametrize("typ", [set, frozenset, Set, FrozenSet])
def test_set_any(typ):
    assert make_schema(typ) == {"type": "array", "uniqueItems": True}


@pytest.mark.parametrize("cls", [set, frozenset, Set, FrozenSet])
def test_set_typed(cls):
    typ = cls[int]
    assert make_schema(typ) == {
        "type": "array",
        "uniqueItems": True,
        "items": {"type": "integer"},
    }


@pytest.mark.parametrize("cls", [tuple, Tuple])
def test_tuple(cls):
    typ = cls[int, float, str]
    assert make_schema(typ) == {
        "type": "array",
        "minItems": 3,
        "maxItems": 3,
        "items": False,
        "prefixItems": [
            {"type": "integer"},
            {"type": "number"},
            {"type": "string"},
        ],
    }


@pytest.mark.parametrize("cls", [tuple, Tuple])
def test_empty_tuple(cls):
    typ = cls[()]
    assert make_schema(typ) == {
        "type": "array",
        "minItems": 0,
        "maxItems": 0,
    }


@pytest.mark.parametrize("typ", [dict, Dict])
def test_dict_any(typ):
    assert make_schema(typ) == {"type": "object"}


@pytest.mark.parametrize("cls", [dict, Dict])
def test_dict_typed(cls):
    typ = cls[str, int]
    assert make_schema(typ) == {
        "type": "object",
        "additionalProperties": {"type": "integer"},
    }


@py315_or_later_only
def test_frozendict_any():
    assert make_schema(frozendict) == {"type": "object"}


@py315_or_later_only
def test_frozendict_typed():
    typ = frozendict[str, bool]
    assert make_schema(typ) == {
        "type": "object",
        "additionalProperties": {"type": "boolean"},
    }


def test_abstract_sequence():
    # Only testing one here, the main tests are in `test_inspect`
    typ = typing.Sequence[int]
    assert make_schema(typ) == {"type": "array", "items": {"type": "integer"}}


def test_abstract_mapping():
    # Only testing one here, the main tests are in `test_inspect`
    typ = typing.MutableMapping[str, int]
    assert make_schema(typ) == {
        "type": "object",
        "additionalProperties": {"type": "integer"},
    }


def test_int_enum():
    class Example(enum.IntEnum):
        C = 1
        B = 3
        A = 2

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {"Example": {"title": "Example", "enum": [1, 2, 3]}},
    }


def test_enum():
    class Example(enum.Enum):
        """A docstring"""

        C = "x"
        B = "z"
        A = "y"

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "description": "A docstring",
                "enum": ["x", "y", "z"],
            }
        },
    }


def test_int_literal():
    assert make_schema(Literal[3, 1, 2]) == {"enum": [1, 2, 3]}


def test_str_literal():
    assert make_schema(Literal["c", "a", "b"]) == {"enum": ["a", "b", "c"]}


def test_mixed_literal():
    # A Literal may mix value types; building its schema must not crash trying
    # to sort values of incomparable types (gh#1018).
    assert make_schema(Literal[1, None]) == {"enum": [None, 1]}
    assert make_schema(Literal[True, "yes"]) == {"enum": [True, "yes"]}


def test_struct_object():
    class Point(structtype.Struct):
        struct_config = StructConfig(forbid_unknown_fields=True)
        x: int
        y: int

    class Polygon(structtype.Struct):
        """An example docstring"""

        vertices: list[Point]
        name: str | None = None
        metadata: dict[str, str] = {}

    assert make_schema(Polygon) == {
        "$ref": "#/$defs/Polygon",
        "$defs": {
            "Polygon": {
                "title": "Polygon",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "vertices": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/Point"},
                    },
                    "name": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "default": None,
                    },
                    "metadata": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "default": {},
                    },
                },
                "required": ["vertices"],
            },
            "Point": {
                "title": "Point",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["x", "y"],
                "additionalProperties": False,
            },
        },
    }


@pytest.mark.parametrize(
    "annotation, factory, expected_default",
    [
        (list, list, []),
        (dict, dict, {}),
        (set, set, []),
        (frozenset, frozenset, []),
        (tuple, tuple, []),
        (bytearray, bytearray, ""),
    ],
)
def test_struct_factory_defaults(annotation, factory, expected_default):
    class Example(structtype.Struct):
        a: annotation = Factory(factory)

    schema = make_schema(Example)
    assert schema["$defs"]["Example"]["properties"]["a"]["default"] == expected_default
    # The returned schema must be encodable by the stdlib json module
    assert json.loads(json.dumps(schema)) == json.loads(
        structtype.json_schema_dump(Example).decode()
    )


def test_struct_mutable_literal_default_normalized():
    class Example(structtype.Struct):
        tags: Set[str] = set()

    schema = make_schema(Example)
    assert schema["$defs"]["Example"]["properties"]["tags"]["default"] == []
    assert isinstance(schema["$defs"]["Example"]["properties"]["tags"]["default"], list)
    json.dumps(schema)  # stdlib round-trip must not raise


@pytest.mark.parametrize("forbid_unknown_fields", [False, True])
def test_struct_array_like(forbid_unknown_fields):
    class Example(structtype.Struct):
        """An example docstring"""

        struct_config = StructConfig(array_like=True, forbid_unknown_fields=forbid_unknown_fields)

        a: int
        b: str
        c: list[int] = []
        d: dict[str, int] = {}

    sol = {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "description": "An example docstring",
                "type": "array",
                "prefixItems": [
                    {"type": "integer"},
                    {"type": "string"},
                    {"type": "array", "items": {"type": "integer"}, "default": []},
                    {
                        "type": "object",
                        "additionalProperties": {"type": "integer"},
                        "default": {},
                    },
                ],
                "minItems": 2,
            }
        },
    }
    if forbid_unknown_fields:
        sol["$defs"]["Example"]["maxItems"] = 4
    assert make_schema(Example) == sol


@pytest.mark.parametrize(
    "tag, min_items, payload",
    [(False, 0, b"[]"), (True, 1, b'["Example"]')],
)
def test_struct_array_like_all_fields_optional(tag, min_items, payload):
    class Example(structtype.Struct):
        struct_config = StructConfig(array_like=True, tag=tag)

        a: int = 1
        b: list[int] = Factory(list)

    schema = make_schema(Example)["$defs"]["Example"]
    assert Example.struct_validate_json(payload) == Example()
    assert schema["minItems"] == min_items


def test_struct_no_fields():
    class Example(structtype.Struct):
        pass

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "type": "object",
                "properties": {},
                "required": [],
            }
        },
    }


def test_struct_object_tagged():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int
        y: int

    assert make_schema(Point) == {
        "$ref": "#/$defs/Point",
        "$defs": {
            "Point": {
                "title": "Point",
                "type": "object",
                "properties": {
                    "type": {"enum": ["Point"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["type", "x", "y"],
            }
        },
    }


def test_struct_array_tagged():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True, array_like=True)
        x: int
        y: int

    assert make_schema(Point) == {
        "$ref": "#/$defs/Point",
        "$defs": {
            "Point": {
                "title": "Point",
                "type": "array",
                "prefixItems": [
                    {"enum": ["Point"]},
                    {"type": "integer"},
                    {"type": "integer"},
                ],
                "minItems": 3,
            }
        },
    }


def test_struct_keyword_only():
    class Base(structtype.Struct):
        struct_config = StructConfig(kw_only=True)
        x: int = 1
        y: int
        z: int = 2

    class Test(Base):
        a: int
        b: int = 0

    assert make_schema(Test) == {
        "$ref": "#/$defs/Test",
        "$defs": {
            "Test": {
                "title": "Test",
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "default": 1},
                    "y": {"type": "integer"},
                    "z": {"type": "integer", "default": 2},
                    "a": {"type": "integer"},
                    "b": {"type": "integer", "default": 0},
                },
                "required": ["y", "a"],
            }
        },
    }


def test_struct_array_keyword_only():
    class Base(structtype.Struct):
        struct_config = StructConfig(kw_only=True, array_like=True)
        x: int = 1
        y: int
        z: int = 2

    class Test(Base):
        a: int
        b: int = 0

    assert make_schema(Test) == {
        "$ref": "#/$defs/Test",
        "$defs": {
            "Test": {
                "title": "Test",
                "type": "array",
                "prefixItems": [
                    {"type": "integer", "default": 1},
                    {"type": "integer"},
                    {"type": "integer", "default": 2},
                    {"type": "integer"},
                    {"type": "integer", "default": 0},
                ],
                "minItems": 4,
            }
        },
    }


def test_typing_namedtuple():
    class Example(NamedTuple):
        """An example docstring"""

        a: str
        b: bool
        c: int = 0

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "description": "An example docstring",
                "type": "array",
                "prefixItems": [
                    {"type": "string"},
                    {"type": "boolean"},
                    {"type": "integer", "default": 0},
                ],
                "minItems": 2,
                "maxItems": 3,
            }
        },
    }


def test_collections_namedtuple():
    Example = namedtuple("Example", ["a", "b", "c"], defaults=(0,))

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "type": "array",
                "prefixItems": [{}, {}, {"default": 0}],
                "minItems": 2,
                "maxItems": 3,
            }
        },
    }


def test_generic_namedtuple():
    NamedTuple = pytest.importorskip("typing_extensions").NamedTuple

    class Ex(NamedTuple, Generic[T]):
        """An example docstring"""

        x: T
        y: list[T]

    assert make_schema(Ex) == {
        "$ref": "#/$defs/Ex",
        "$defs": {
            "Ex": {
                "title": "Ex",
                "description": "An example docstring",
                "type": "array",
                "prefixItems": [{}, {"type": "array"}],
                "minItems": 2,
                "maxItems": 2,
            },
        },
    }

    assert make_schema(Ex[int]) == {
        "$ref": "#/$defs/Ex_int_",
        "$defs": {
            "Ex_int_": {
                "title": "Ex[int]",
                "description": "An example docstring",
                "type": "array",
                "prefixItems": [
                    {"type": "integer"},
                    {"type": "array", "items": {"type": "integer"}},
                ],
                "minItems": 2,
                "maxItems": 2,
            },
        },
    }


@pytest.mark.parametrize("use_typing_extensions", [False, True])
def test_typeddict(use_typing_extensions):
    if use_typing_extensions:
        tex = pytest.importorskip("typing_extensions")
        cls = tex.TypedDict
    else:
        cls = TypedDict

    class Example(cls):
        """An example docstring"""

        a: str
        b: bool
        c: int

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "boolean"},
                    "c": {"type": "integer"},
                },
                "required": ["a", "b", "c"],
            }
        },
    }


def test_component_names_collide_in_same_module():
    def make(value_type):
        class Response(Struct):
            value: value_type

        return Response

    first = make(int)
    second = make(str)
    third = make(bool)
    assert first.__qualname__ == second.__qualname__ == third.__qualname__

    schemas, components = structtype.json_schema_components((first, second, third))
    assert len(components) == 3
    assert len({schema["$ref"] for schema in schemas}) == 3
    for schema, expected in zip(schemas, ["integer", "string", "boolean"]):
        name = schema["$ref"].rsplit("/", 1)[1]
        assert components[name]["properties"]["value"] == {"type": expected}


def test_component_name_references_empty_name():
    Empty = type("", (Struct,), {"__annotations__": {"value": int}})
    Empty.__qualname__ = ""

    schemas, components = structtype.json_schema_components((Empty,))
    assert schemas == ({"$ref": "#/$defs/"},)
    assert components == {
        "": {
            "title": "",
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
        }
    }


@pytest.mark.parametrize("annotated", [False, True])
def test_dict_string_literal_key_schema(annotated):
    key_type = Literal["apple", "banana"]
    if annotated:
        key_type = Annotated[key_type, Field(title="fruit")]

    typ = dict[key_type, int]
    schema = structtype.json_schema(typ)
    expected = {"enum": ["apple", "banana"]}
    if annotated:
        expected["title"] = "fruit"
    assert schema["propertyNames"] == expected
    assert schema["additionalProperties"] == {"type": "integer"}


@pytest.mark.parametrize("base", [enum.Enum, str])
@pytest.mark.parametrize("annotated", [False, True])
def test_dict_string_enum_key_schema(base, annotated):
    if base is str:

        class Fruit(str, enum.Enum):
            APPLE = "apple"
            BANANA = "banana"

    else:

        class Fruit(enum.Enum):
            APPLE = "apple"
            BANANA = "banana"

    key_type = Fruit
    if annotated:
        key_type = Annotated[key_type, Field(title="fruit")]

    typ = dict[key_type, int]
    schema = structtype.json_schema(typ)
    expected = {"$ref": "#/$defs/Fruit"}
    if annotated:
        expected["title"] = "fruit"
    assert schema["propertyNames"] == expected
    assert schema["$defs"]["Fruit"]["enum"] == ["apple", "banana"]


def test_dict_integer_keys_do_not_use_string_property_names():
    class Number(enum.IntEnum):
        ONE = 1
        TWO = 2

    for key_type in (int, Literal[1, 2], Number):
        schema = structtype.json_schema(dict[key_type, int])
        assert "propertyNames" not in schema


def test_dataclass_default_factory_schema():
    @dataclass
    class Example:
        x: list[int] = field(default_factory=list)
        y: dict[str, str] = field(default_factory=dict)

    schema = structtype.json_schema(Example)["$defs"]["Example"]
    assert schema["properties"]["x"] == {
        "type": "array",
        "items": {"type": "integer"},
        "default": [],
    }
    assert schema["properties"]["y"] == {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "default": {},
    }


def test_flag_schema_includes_declared_members():
    class Permissions(enum.Flag):
        NONE = 0
        READ = 1
        WRITE = 2
        BOTH = 3
        BOTH_ALIAS = 3

    schema = structtype.json_schema(Permissions)
    assert schema["$defs"]["Permissions"]["enum"] == [0, 1, 2, 3]


def test_typeddict_annotated_required_metadata():
    class Example(TypedDict):
        x: Annotated[NotRequired[int], Field(title="X")]
        y: Annotated[Required[int], Field(title="Y")]
        z: int

    schema = make_schema(Example)["$defs"]["Example"]
    assert schema["properties"] == {
        "x": {"title": "X", "type": "integer"},
        "y": {"title": "Y", "type": "integer"},
        "z": {"type": "integer"},
    }
    assert schema["required"] == ["y", "z"]


def test_typeddict_annotated_required_constraint():
    class Example(TypedDict):
        x: Annotated[Required[int], NumericConstraint(ge=0)]

    schema = make_schema(Example)["$defs"]["Example"]
    assert schema["properties"] == {"x": {"type": "integer", "minimum": 0}}
    assert schema["required"] == ["x"]


@pytest.mark.parametrize("use_typing_extensions", [False, True])
def test_typeddict_optional(use_typing_extensions):
    if use_typing_extensions:
        tex = pytest.importorskip("typing_extensions")
        cls = tex.TypedDict
    else:
        cls = TypedDict

    class Base(cls):
        a: str
        b: bool

    class Example(Base, total=False):
        """An example docstring"""

        c: int

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "boolean"},
                    "c": {"type": "integer"},
                },
                "required": ["a", "b"],
            }
        },
    }


def test_generic_typeddict():
    TypedDict = pytest.importorskip("typing_extensions").TypedDict

    class Ex(TypedDict, Generic[T]):
        """An example docstring"""

        x: T
        y: list[T]

    assert make_schema(Ex) == {
        "$ref": "#/$defs/Ex",
        "$defs": {
            "Ex": {
                "title": "Ex",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {},
                    "y": {"type": "array"},
                },
                "required": ["x", "y"],
            },
        },
    }

    assert make_schema(Ex[int]) == {
        "$ref": "#/$defs/Ex_int_",
        "$defs": {
            "Ex_int_": {
                "title": "Ex[int]",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["x", "y"],
            },
        },
    }


@pytest.mark.parametrize("module", ["dataclasses", "attrs"])
def test_dataclass_or_attrs(module):
    m = pytest.importorskip(module)
    if module == "attrs":
        decorator = m.define
        factory_default = m.field(factory=dict)
    else:
        decorator = m.dataclass
        factory_default = m.field(default_factory=dict)

    @decorator
    class Point:
        x: int
        y: int

    @decorator
    class Polygon:
        """An example docstring"""

        vertices: list[Point]
        name: str | None = None
        metadata: dict[str, str] = factory_default

    assert make_schema(Polygon) == {
        "$ref": "#/$defs/Polygon",
        "$defs": {
            "Polygon": {
                "title": "Polygon",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "vertices": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/Point"},
                    },
                    "name": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "default": None,
                    },
                    "metadata": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "default": {},
                    },
                },
                "required": ["vertices"],
            },
            "Point": {
                "title": "Point",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["x", "y"],
            },
        },
    }


@pytest.mark.parametrize("module", ["dataclasses", "attrs"])
def test_generic_dataclass_or_attrs(module):
    m = pytest.importorskip(module)
    decorator = m.define if module == "attrs" else m.dataclass

    @decorator
    class Ex(Generic[T]):
        """An example docstring"""

        x: T
        y: list[T]

    assert make_schema(Ex) == {
        "$ref": "#/$defs/Ex",
        "$defs": {
            "Ex": {
                "title": "Ex",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {},
                    "y": {"type": "array"},
                },
                "required": ["x", "y"],
            },
        },
    }

    assert make_schema(Ex[int]) == {
        "$ref": "#/$defs/Ex_int_",
        "$defs": {
            "Ex_int_": {
                "title": "Ex[int]",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["x", "y"],
            },
        },
    }


def test_optional_struct_null_last():
    class Example(structtype.Struct):
        x: int

    assert make_schema(Optional[Example]) == {
        "anyOf": [{"$ref": "#/$defs/Example"}, {"type": "null"}],
        "$defs": {
            "Example": {
                "title": "Example",
                "type": "object",
                "properties": {"x": {"type": "integer"}},
                "required": ["x"],
            }
        },
    }


def test_optional_union_null_last():
    assert make_schema(Union[int, None, str]) == {
        "anyOf": [{"type": "integer"}, {"type": "string"}, {"type": "null"}],
    }


@pytest.mark.parametrize("use_union_operator", [False, True])
def test_union(use_union_operator):
    class Example(structtype.Struct):
        x: int
        y: int

    if use_union_operator:
        typ = int | str | Example
    else:
        typ = Union[int, str, Example]

    assert make_schema(typ) == {
        "anyOf": [
            {"type": "integer"},
            {"type": "string"},
            {"$ref": "#/$defs/Example"},
        ],
        "$defs": {
            "Example": {
                "title": "Example",
                "type": "object",
                "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
                "required": ["x", "y"],
            }
        },
    }


def test_field_examples_not_aliased():
    ann = Annotated[int, Field(examples=[1, 2])]
    schema = make_schema(ann)
    schema["examples"].append(3)
    assert make_schema(ann)["examples"] == [1, 2]


def test_tagged_union_member_field_metadata_preserved():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int

    class Point3D(Point):
        y: int

    schema = make_schema(Annotated[Point, Field(description="the point")] | Point3D)
    assert schema["anyOf"][0] == {
        "$ref": "#/$defs/Point",
        "description": "the point",
    }


def test_tagged_union_int_tag_mapping_keys_are_strings():
    class A(structtype.Struct):
        struct_config = StructConfig(tag=1)
        x: int

    class B(structtype.Struct):
        struct_config = StructConfig(tag=2)
        x: int
        y: int

    schema = make_schema(A | B)
    assert schema["discriminator"]["mapping"] == {
        "1": "#/$defs/A",
        "2": "#/$defs/B",
    }


def test_struct_tagged_union():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int
        y: int

    class Point3D(Point):
        z: int

    assert make_schema(Point | Point3D) == {
        "anyOf": [{"$ref": "#/$defs/Point"}, {"$ref": "#/$defs/Point3D"}],
        "discriminator": {
            "mapping": {"Point": "#/$defs/Point", "Point3D": "#/$defs/Point3D"},
            "propertyName": "type",
        },
        "$defs": {
            "Point": {
                "properties": {
                    "type": {"enum": ["Point"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["type", "x", "y"],
                "title": "Point",
                "type": "object",
            },
            "Point3D": {
                "properties": {
                    "type": {"enum": ["Point3D"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "z": {"type": "integer"},
                },
                "required": ["type", "x", "y", "z"],
                "title": "Point3D",
                "type": "object",
            },
        },
    }
    assert make_schema(Point | Point3D) == make_schema(Union[Point, Point3D])


def test_struct_tagged_union_with_none():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int
        y: int

    class Point3D(Point):
        z: int

    schema = make_schema(Union[Point, Point3D, None])
    assert schema["anyOf"] == [
        {
            "anyOf": [{"$ref": "#/$defs/Point"}, {"$ref": "#/$defs/Point3D"}],
            "discriminator": {
                "mapping": {"Point": "#/$defs/Point", "Point3D": "#/$defs/Point3D"},
                "propertyName": "type",
            },
        },
        {"type": "null"},
    ]
    assert "discriminator" not in schema


def test_struct_tagged_union_mixed_types():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int
        y: int

    class Point3D(Point):
        z: int

    assert make_schema(Point | Point3D | int | float) == {
        "anyOf": [
            {"type": "integer"},
            {"type": "number"},
            {
                "anyOf": [{"$ref": "#/$defs/Point"}, {"$ref": "#/$defs/Point3D"}],
                "discriminator": {
                    "mapping": {"Point": "#/$defs/Point", "Point3D": "#/$defs/Point3D"},
                    "propertyName": "type",
                },
            },
        ],
        "$defs": {
            "Point": {
                "properties": {
                    "type": {"enum": ["Point"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["type", "x", "y"],
                "title": "Point",
                "type": "object",
            },
            "Point3D": {
                "properties": {
                    "type": {"enum": ["Point3D"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "z": {"type": "integer"},
                },
                "required": ["type", "x", "y", "z"],
                "title": "Point3D",
                "type": "object",
            },
        },
    }


def test_struct_tagged_union_with_none_and_other():
    class Point(structtype.Struct):
        struct_config = StructConfig(tag=True)
        x: int
        y: int

    class Point3D(Point):
        z: int

    schema = make_schema(Union[Point, Point3D, int, None])
    assert schema["anyOf"] == [
        {"type": "integer"},
        {
            "anyOf": [{"$ref": "#/$defs/Point"}, {"$ref": "#/$defs/Point3D"}],
            "discriminator": {
                "mapping": {"Point": "#/$defs/Point", "Point3D": "#/$defs/Point3D"},
                "propertyName": "type",
            },
        },
        {"type": "null"},
    ]
    assert "discriminator" not in schema


def test_optional_union_null_member_metadata_preserved():
    NullWithMeta = Annotated[None, structtype.Field(description="explicitly unset")]

    assert make_schema(Union[int, NullWithMeta]) == {
        "anyOf": [
            {"type": "integer"},
            {"type": "null", "description": "explicitly unset"},
        ],
    }


def test_struct_array_union():
    class Point(structtype.Struct):
        struct_config = StructConfig(array_like=True, tag=True)
        x: int
        y: int

    class Point3D(Point):
        z: int

    assert make_schema(Point | Point3D) == {
        "anyOf": [{"$ref": "#/$defs/Point"}, {"$ref": "#/$defs/Point3D"}],
        "$defs": {
            "Point": {
                "minItems": 3,
                "prefixItems": [
                    {"enum": ["Point"]},
                    {"type": "integer"},
                    {"type": "integer"},
                ],
                "title": "Point",
                "type": "array",
            },
            "Point3D": {
                "minItems": 4,
                "prefixItems": [
                    {"enum": ["Point3D"]},
                    {"type": "integer"},
                    {"type": "integer"},
                    {"type": "integer"},
                ],
                "title": "Point3D",
                "type": "array",
            },
        },
    }


def test_struct_unset_fields():
    class Ex(structtype.Struct):
        x: int | structtype.UnsetType = structtype.UNSET

    assert make_schema(Ex) == {
        "$ref": "#/$defs/Ex",
        "$defs": {
            "Ex": {
                "properties": {"x": {"type": "integer"}},
                "required": [],
                "title": "Ex",
                "type": "object",
            }
        },
    }


def test_generic_struct():
    class Ex(structtype.Struct, Generic[T]):
        """An example docstring"""

        x: T
        y: list[T]

    assert make_schema(Ex) == {
        "$ref": "#/$defs/Ex",
        "$defs": {
            "Ex": {
                "title": "Ex",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {},
                    "y": {"type": "array"},
                },
                "required": ["x", "y"],
            },
        },
    }

    assert make_schema(Ex[int]) == {
        "$ref": "#/$defs/Ex_int_",
        "$defs": {
            "Ex_int_": {
                "title": "Ex[int]",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["x", "y"],
            },
        },
    }


def test_generic_struct_tagged_union():
    class Point(structtype.Struct, Generic[T]):
        struct_config = StructConfig(tag=True)
        x: T
        y: T

    class Point3D(Point[T]):
        z: T

    sol = {
        "anyOf": [{"$ref": "#/$defs/Point_int_"}, {"$ref": "#/$defs/Point3D_int_"}],
        "discriminator": {
            "mapping": {
                "Point": "#/$defs/Point_int_",
                "Point3D": "#/$defs/Point3D_int_",
            },
            "propertyName": "type",
        },
        "$defs": {
            "Point_int_": {
                "properties": {
                    "type": {"enum": ["Point"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["type", "x", "y"],
                "title": "Point[int]",
                "type": "object",
            },
            "Point3D_int_": {
                "properties": {
                    "type": {"enum": ["Point3D"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "z": {"type": "integer"},
                },
                "required": ["type", "x", "y", "z"],
                "title": "Point3D[int]",
                "type": "object",
            },
        },
    }
    res = make_schema(Point[int] | Point3D[int])
    assert res == sol


@pytest.mark.parametrize(
    "field, constraint",
    [
        ("ge", "minimum"),
        ("gt", "exclusiveMinimum"),
        ("le", "maximum"),
        ("lt", "exclusiveMaximum"),
        ("multiple_of", "multipleOf"),
    ],
)
def test_numeric_metadata(field, constraint):
    typ = Annotated[int, NumericConstraint(**{field: 2})]
    assert make_schema(typ) == {"type": "integer", constraint: 2}


@pytest.mark.parametrize(
    "field, val, constraint",
    [
        ("pattern", "[a-z]*", "pattern"),
        ("min_length", 0, "minLength"),
        ("max_length", 3, "maxLength"),
    ],
)
def test_string_metadata(field, val, constraint):
    typ = Annotated[str, StrConstraint(**{field: val})]
    assert make_schema(typ) == {"type": "string", constraint: val}


@pytest.mark.parametrize(
    "field, val, constraint",
    [
        ("pattern", "[a-z]*", "pattern"),
        ("min_length", 0, "minLength"),
        ("max_length", 3, "maxLength"),
    ],
)
def test_dict_key_metadata(field, val, constraint):
    typ = Annotated[str, StrConstraint(**{field: val})]
    assert make_schema(dict[typ, int]) == {
        "type": "object",
        "additionalProperties": {"type": "integer"},
        "propertyNames": {constraint: val},
    }


@pytest.mark.parametrize(
    "key_type, property_names",
    [
        (Annotated[str, Field(title="key")], {"title": "key"}),
        (
            Annotated[str, Field(title="key"), StrConstraint(pattern="^A$")],
            {"title": "key", "pattern": "^A$"},
        ),
    ],
)
def test_dict_key_metadata_with_schema_metadata(key_type, property_names):
    assert make_schema(dict[key_type, int]) == {
        "type": "object",
        "additionalProperties": {"type": "integer"},
        "propertyNames": property_names,
    }


@pytest.mark.parametrize("typ", [bytes, bytearray, memoryview])
@pytest.mark.parametrize(
    "field, n, constraint",
    [("min_length", 2, "minLength"), ("max_length", 7, "maxLength")],
)
def test_binary_metadata(typ, field, n, constraint):
    n2 = len(b64encode(b"x" * n))
    typ = Annotated[typ, BytesConstraint(**{field: n})]
    assert make_schema(typ) == {
        "type": "string",
        constraint: n2,
        "contentEncoding": "base64",
    }


@pytest.mark.parametrize("typ", [list, tuple])
@pytest.mark.parametrize(
    "field, constraint",
    [("min_length", "minItems"), ("max_length", "maxItems")],
)
def test_array_metadata(typ, field, constraint):
    typ = Annotated[typ, CollectionConstraint(**{field: 2})]
    assert make_schema(typ) == {"type": "array", constraint: 2}


@pytest.mark.parametrize("typ", [set, frozenset])
@pytest.mark.parametrize(
    "field, constraint",
    [("min_length", "minItems"), ("max_length", "maxItems")],
)
def test_set_metadata(typ, field, constraint):
    typ = Annotated[typ[int], CollectionConstraint(**{field: 2})]
    assert make_schema(typ) == {
        "type": "array",
        "uniqueItems": True,
        "items": {"type": "integer"},
        constraint: 2,
    }


@pytest.mark.parametrize(
    "field, constraint",
    [("min_length", "minProperties"), ("max_length", "maxProperties")],
)
def test_object_metadata(field, constraint):
    typ = Annotated[dict, CollectionConstraint(**{field: 2})]
    assert make_schema(typ) == {"type": "object", constraint: 2}


def test_generic_metadata():
    typ = Annotated[
        int,
        Field(
            title="the title",
            description="the description",
            examples=[1, 2, 3],
            json_schema_extra={"title": "an override", "default": 1},
        ),
    ]
    assert make_schema(typ) == {
        "type": "integer",
        "title": "an override",
        "description": "the description",
        "examples": [1, 2, 3],
        "default": 1,
    }


def test_json_schema_extra_overrides_native_format():
    typ = Annotated[pathlib.Path, Field(json_schema_extra={"format": "uri"})]
    assert make_schema(typ) == {"type": "string", "format": "uri"}


def test_json_schema_extra_overrides_native_type():
    typ = Annotated[decimal.Decimal, Field(json_schema_extra={"type": "number"})]
    assert make_schema(typ) == {"type": "number", "format": "decimal"}


def test_json_schema_extra_format_on_custom_type():
    typ = Annotated[complex, Field(json_schema_extra={"format": "uri"})]
    assert make_schema(typ) == {"format": "uri"}


def test_json_schema_extra_replaces_list_values():
    typ = Annotated[
        Literal["a", "b"], Field(json_schema_extra={"enum": ["a", "b", "c"]})
    ]
    assert make_schema(typ) == {"enum": ["a", "b", "c"]}


def test_json_schema_extra_merges_with_ref():
    class Ex(structtype.Struct):
        x: int

    typ = Annotated[Ex, Field(json_schema_extra={"description": "custom"})]
    (s,), components = json_schema_components([typ])
    assert s == {"$ref": "#/$defs/Ex", "description": "custom"}
    assert components["Ex"]["type"] == "object"


def test_json_schema_extra_merges_nested_dicts():
    typ = Annotated[list[str], Field(json_schema_extra={"items": {"minLength": 3}})]
    assert make_schema(typ) == {
        "type": "array",
        "items": {"type": "string", "minLength": 3},
    }


def test_deprecated_metadata():
    typ = Annotated[str, Field(deprecated=True)]
    assert make_schema(typ) == {"type": "string", "deprecated": True}

    typ = Annotated[str, Field(deprecated=False)]
    assert make_schema(typ) == {"type": "string", "deprecated": False}

    typ = Annotated[str, Field()]
    assert make_schema(typ) == {"type": "string"}


def test_component_names_collide():
    s1 = """
    import structtype

    class Ex(structtype.Struct):
        x: int
        y: int
    """

    s2 = """
    import structtype

    class Ex(structtype.Struct):
        a: str
        b: str
    """

    with temp_module(s1) as m1, temp_module(s2) as m2:
        (r1, r2), components = json_schema_components([m1.Ex, m2.Ex])

    assert r1 == {"$ref": f"#/$defs/{m1.__name__}.Ex"}
    assert r2 == {"$ref": f"#/$defs/{m2.__name__}.Ex"}
    assert components == {
        f"{m1.__name__}.Ex": {
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
            "required": ["x", "y"],
            "title": "Ex",
            "type": "object",
        },
        f"{m2.__name__}.Ex": {
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a", "b"],
            "title": "Ex",
            "type": "object",
        },
    }


def test_schema_components_collects_subtypes():
    class ExEnum(enum.Enum):
        A = 1

    class ExStruct(structtype.Struct):
        b: set[frozenset[ExEnum]] | int

    class ExDict(TypedDict):
        c: tuple[ExStruct, ...]

    class ExTuple(NamedTuple):
        d: list[ExDict]

    @dataclass
    class ExDataclass:
        e: list[ExTuple]

    (s,), components = json_schema_components([dict[str, ExDataclass]])

    r1 = {"$ref": "#/$defs/ExEnum"}
    r2 = {"$ref": "#/$defs/ExStruct"}
    r3 = {"$ref": "#/$defs/ExDict"}
    r4 = {"$ref": "#/$defs/ExTuple"}
    r5 = {"$ref": "#/$defs/ExDataclass"}

    assert s == {"type": "object", "additionalProperties": r5}
    assert components == {
        "ExEnum": {"enum": [1], "title": "ExEnum"},
        "ExStruct": {
            "type": "object",
            "title": "ExStruct",
            "properties": {
                "b": {
                    "anyOf": [
                        {
                            "items": {
                                "items": r1,
                                "type": "array",
                                "uniqueItems": True,
                            },
                            "type": "array",
                            "uniqueItems": True,
                        },
                        {"type": "integer"},
                    ]
                }
            },
            "required": ["b"],
        },
        "ExDict": {
            "title": "ExDict",
            "type": "object",
            "properties": {"c": {"items": r2, "type": "array"}},
            "required": ["c"],
        },
        "ExTuple": {
            "title": "ExTuple",
            "type": "array",
            "prefixItems": [{"items": r3, "type": "array"}],
            "maxItems": 1,
            "minItems": 1,
        },
        "ExDataclass": {
            "title": "ExDataclass",
            "type": "object",
            "properties": {"e": {"items": r4, "type": "array"}},
            "required": ["e"],
        },
    }


def test_ref_template():
    class Ex1(structtype.Struct):
        a: int

    class Ex2(structtype.Struct):
        b: Ex1

    (s1, s2), components = json_schema_components(
        [Ex1, Ex2], ref_template="#/definitions/{name}"
    )

    assert s1 == {"$ref": "#/definitions/Ex1"}
    assert s2 == {"$ref": "#/definitions/Ex2"}

    assert components == {
        "Ex1": {
            "title": "Ex1",
            "type": "object",
            "properties": {"a": {"type": "integer"}},
            "required": ["a"],
        },
        "Ex2": {
            "title": "Ex2",
            "type": "object",
            "properties": {"b": s1},
            "required": ["b"],
        },
    }


def test_multiline_docstring():
    class Example(structtype.Struct):
        """
            indented first line

        last line.
        """

        pass

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "description": "    indented first line\n\nlast line.",
                "title": "Example",
                "type": "object",
                "properties": {},
                "required": [],
            }
        },
    }


# Pydantic v2 schema tests
def test_pydantic_simple():
    pydantic = pytest.importorskip("pydantic")

    class Point(pydantic.BaseModel):
        x: int
        y: int

    assert make_schema(Point) == {
        "$ref": "#/$defs/Point",
        "$defs": {
            "Point": {
                "title": "Point",
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["x", "y"],
            },
        },
    }


def test_pydantic_with_defaults():
    pydantic = pytest.importorskip("pydantic")

    class User(pydantic.BaseModel):
        name: str
        age: int = 0
        active: bool = True
        tags: list[str] = pydantic.Field(default_factory=list)

    assert make_schema(User) == {
        "$ref": "#/$defs/User",
        "$defs": {
            "User": {
                "title": "User",
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "age": {"type": "integer", "default": 0},
                    "active": {"type": "boolean", "default": True},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": [],
                    },
                },
                "required": ["name"],
            },
        },
    }


def test_pydantic_nested():
    pydantic = pytest.importorskip("pydantic")

    class Point(pydantic.BaseModel):
        x: float
        y: float

    class Polygon(pydantic.BaseModel):
        """An example docstring"""
        vertices: list[Point]
        name: str | None = None

    assert make_schema(Polygon) == {
        "$ref": "#/$defs/Polygon",
        "$defs": {
            "Polygon": {
                "title": "Polygon",
                "description": "An example docstring",
                "type": "object",
                "properties": {
                    "vertices": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/Point"},
                    },
                    "name": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "default": None,
                    },
                },
                "required": ["vertices"],
            },
            "Point": {
                "title": "Point",
                "type": "object",
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                },
                "required": ["x", "y"],
            },
        },
    }


def test_pydantic_with_alias():
    pydantic = pytest.importorskip("pydantic")

    class Example(pydantic.BaseModel):
        first_name: str = pydantic.Field(alias="firstName")
        last_name: str = pydantic.Field(serialization_alias="lastName")
        email: str

    assert make_schema(Example) == {
        "$ref": "#/$defs/Example",
        "$defs": {
            "Example": {
                "title": "Example",
                "type": "object",
                "properties": {
                    "firstName": {"type": "string"},
                    "lastName": {"type": "string"},
                    "email": {"type": "string"},
                },
                "required": ["firstName", "lastName", "email"],
            },
        },
    }


# ------------------------------------------------------------------
# Coverage: json_schema_dump body (_json_schema.py:119)
# ------------------------------------------------------------------
def test_json_schema_dump():
    class _DumpTarget(structtype.Struct):
        name: str
        value: int

    s = json_schema_dump(_DumpTarget)
    assert isinstance(s, bytes)
    assert b"_DumpTarget" in s


# ------------------------------------------------------------------
# Coverage: enum auto-docstring suppression (_json_schema.py:240)
# ------------------------------------------------------------------
class _ColorNoDoc(enum.Enum):
    RED = 1
    BLUE = 2


class _ColorWithDoc(enum.Enum):
    "Custom color enum."
    RED = 1
    BLUE = 2


def test_enum_no_doc_no_description():
    s = make_schema(_ColorNoDoc)
    assert "description" not in s["$defs"]["_ColorNoDoc"]


def test_enum_with_doc_has_description():
    s = make_schema(_ColorWithDoc)
    assert s["$defs"]["_ColorWithDoc"].get("description") == "Custom color enum."


def test_schema_uses_alias_not_python_name():
    class Aliased(structtype.Struct):
        x: Annotated[int, Field(alias="xx")]

    class Renamed(structtype.Struct):
        struct_config = StructConfig(rename="upper")
        y: int

    for cls, alias, python_name in (
        (Aliased, "xx", "x"),
        (Renamed, "Y", "y"),
    ):
        definition = make_schema(cls)["$defs"][cls.__name__]
        assert alias in definition["properties"]
        assert alias in definition["required"]
        assert python_name not in definition["properties"]
        assert python_name not in definition["required"]
