from typing import Annotated

import pytest

import structtype
from structtype import (
    Constraint,
    Serializer,
    Struct,
    ValidationError,
    Validator,
)


class Custom:
    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return isinstance(other, Custom) and self.value == other.value

    def __repr__(self):
        return f"Custom({self.value!r})"


def test_validator_is_a_one_callable_annotation():
    def load(value):
        return Custom(value)

    validator = Validator(load)
    assert validator(1) == Custom(1)
    assert Validator()(1) == 1

    with pytest.raises(TypeError):
        Validator(load=load)


def test_serializer_is_a_one_callable_annotation():
    def dump(value):
        return value.value

    serializer = Serializer(dump)
    assert serializer(Custom(1)) == 1
    assert Serializer()(Custom(1)) == Custom(1)

    with pytest.raises(TypeError):
        Serializer(dump=dump)
    with pytest.raises(TypeError):
        Serializer(load=dump)


def test_validator_loads_and_serializer_dumps():
    def load(value):
        return Custom(value)

    def dump(value):
        return value.value

    class S(Struct):
        x: Annotated[Custom, Validator(load), Serializer(dump)]

    assert S.struct_validate({"x": 1}) == S(Custom(1))
    assert S.struct_validate_json(b'{"x": 2}') == S(Custom(2))
    assert S(Custom(3)).struct_dump_json() == b'{"x":3}'
    assert S(Custom(3)).struct_dump() == {"x": 3}


def test_validator_constraint_order_and_check_types():
    calls = []

    def load(value):
        calls.append("load")
        return Custom(value)

    def check(value):
        calls.append("check")
        assert value.value >= 0

    def dump(value):
        calls.append("dump")
        return value.value

    class S(Struct):
        x: Annotated[Custom, Validator(load), Serializer(dump), Constraint(check)]

    calls.clear()
    assert S.struct_validate({"x": 1}) == S(Custom(1))
    assert calls == ["load", "check"]

    calls.clear()
    assert S(Custom(1)).struct_check_types() is None
    assert calls == ["check"]

    calls.clear()
    assert S(Custom(2)).struct_dump_json() == b'{"x":2}'
    assert calls == ["dump"]

    calls.clear()
    assert S(Custom(2)).struct_dump() == {"x": 2}
    assert calls == ["dump"]


def test_existing_instance_bypasses_validator():
    calls = []

    def load(value):
        calls.append(value)
        return Custom(value)

    class S(Struct):
        x: Annotated[Custom, Validator(load)]

    instance = S(Custom(1))
    assert S.struct_validate(instance) is instance
    assert calls == []


def test_at_most_one_validator_serializer_and_constraint():
    def fn(value):
        return value

    with pytest.raises(TypeError, match="Multiple `Validator`"):

        class DuplicateValidator(Struct):
            x: Annotated[Custom, Validator(fn), Validator(fn)]

    with pytest.raises(TypeError, match="Multiple `Serializer`"):

        class DuplicateSerializer(Struct):
            x: Annotated[Custom, Serializer(fn), Serializer(fn)]

    with pytest.raises(TypeError, match="Multiple `Constraint`"):

        class DuplicateConstraint(Struct):
            x: Annotated[Custom, Constraint(fn), Constraint(fn)]


def test_validator_and_serializer_native_type_restrictions():
    def fn(value):
        return value

    with pytest.raises(TypeError, match="Validator"):

        class NativeValidator(Struct):
            x: Annotated[int, Validator(fn)]

    with pytest.raises(TypeError, match="Validator"):

        class NativeEmptyValidator(Struct):
            x: Annotated[int, Validator()]

    with pytest.raises(TypeError, match="Serializer"):

        class NativeSerializer(Struct):
            x: Annotated[int, Serializer(fn)]


def test_validator_and_serializer_error_wrapping():
    def bad_load(value):
        raise ValueError("bad load")

    def bad_dump(value):
        raise ValueError("bad dump")

    class Load(Struct):
        x: Annotated[Custom, Validator(bad_load)]

    class Dump(Struct):
        x: Annotated[Custom, Serializer(bad_dump)]

    with pytest.raises(structtype.ValidationError) as rec:
        Load.struct_validate({"x": 1})
    assert isinstance(rec.value.__cause__, ValueError)

    with pytest.raises(structtype.SerializationError) as rec:
        Dump(Custom(1)).struct_dump_json()
    assert isinstance(rec.value.__cause__, ValueError)


def test_validation_error_from_validator_gets_field_path():
    def load(value):
        raise ValidationError("inner validation")

    class S(Struct):
        x: Annotated[Custom, Validator(load)]

    with pytest.raises(ValidationError, match=r"inner validation - at `\$\.x`") as rec:
        S.struct_validate({"x": 1})

    assert type(rec.value) is ValidationError
    assert isinstance(rec.value.__cause__, ValidationError)


def test_validation_error_from_nested_validator_gets_container_path():
    def load(value):
        raise ValidationError("inner validation")

    class S(Struct):
        values: list[Annotated[Custom, Validator(load)]]

    with pytest.raises(
        ValidationError, match=r"inner validation - at `\$\.values\[0\]`"
    ):
        S.struct_validate({"values": [1, 2]})


def test_validation_error_from_constraint_gets_field_path():
    def check(value):
        raise ValidationError("inner constraint")

    class S(Struct):
        x: Annotated[int, Constraint(check)]

    with pytest.raises(ValidationError, match=r"inner constraint - at `\$\.x`"):
        S.struct_validate({"x": 1})


def test_validator_subclass_can_override_call():
    class Upper(Validator):
        def __call__(self, value):
            return Custom(value.upper())

    class S(Struct):
        x: Annotated[Custom, Upper()]

    assert S.struct_validate({"x": "a"}) == S(Custom("A"))


def test_serializer_subclass_can_override_call():
    class Prefix(Serializer):
        def __call__(self, value):
            return "x" + value.value

    class S(Struct):
        x: Annotated[Custom, Prefix()]

    assert S(Custom("a")).struct_dump_json() == b'{"x":"xa"}'
    assert S(Custom("a")).struct_dump() == {"x": "xa"}
