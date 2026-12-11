from typing import Annotated

import pytest

import structtype
from structtype import Serializer, Struct


class Plain(Struct):
    x: int


class Custom:
    pass


def test_exception_surface():
    assert isinstance(structtype.ValidationError("x"), ValueError)
    assert isinstance(structtype.SerializationError("x"), ValueError)
    assert not hasattr(structtype, "DecodeError")
    assert not hasattr(structtype, "EncodeError")


def test_malformed_json_is_validation_error():
    with pytest.raises(structtype.ValidationError) as rec:
        Plain.struct_validate_json(b"{")

    assert type(rec.value) is structtype.ValidationError


def test_schema_error_is_validation_error():
    with pytest.raises(structtype.ValidationError) as rec:
        Plain.struct_validate_json(b'{"x": "bad"}')

    assert type(rec.value) is structtype.ValidationError


@pytest.mark.parametrize(
    "method",
    [
        lambda obj: obj.struct_dump(),
        lambda obj: obj.struct_dump_json(),
        lambda obj: obj.struct_dump_csv(),
    ],
)
def test_unsupported_dump_is_serialization_error(method):
    class HasObject(Struct):
        x: object

    with pytest.raises(structtype.SerializationError):
        method(HasObject(object()))


def test_unsupported_csv_field_is_serialization_error():
    class HasList(Struct):
        x: list[int]

    with pytest.raises(structtype.SerializationError, match="flat scalar"):
        HasList([1]).struct_dump_csv()


def test_serializer_load_error_is_validation_error():
    def load(value):
        raise ValueError("bad load")

    class S(Struct):
        x: Annotated[Custom, Serializer(load=load)]

    with pytest.raises(structtype.ValidationError) as rec:
        S.struct_validate({"x": 1})

    assert type(rec.value) is structtype.ValidationError
    assert isinstance(rec.value.__cause__, ValueError)


@pytest.mark.parametrize("error", [ValueError("bad dump"), RuntimeError("boom")])
def test_serializer_dump_error_is_serialization_error(error):
    def dump(value):
        raise error

    class S(Struct):
        x: Annotated[Custom, Serializer(dump=dump)]

    with pytest.raises(structtype.SerializationError) as rec:
        S(Custom()).struct_dump_json()

    assert type(rec.value) is structtype.SerializationError
    assert rec.value.__cause__ is error


def test_nested_serializer_dump_error_is_serialization_error():
    def dump(value):
        raise ValueError("nested bad dump")

    class S(Struct):
        x: list[Annotated[Custom, Serializer(dump=dump)]]

    with pytest.raises(structtype.SerializationError) as rec:
        S([Custom()]).struct_dump()

    assert isinstance(rec.value.__cause__, ValueError)
