"""Tests for the internal StructMeta metaclass."""

import gc
import re
import secrets
import warnings
from abc import ABCMeta, _abc_init, abstractmethod
from typing import ClassVar

import pytest
from structtype._core import _json_decode, _json_encode

import structtype
from structtype import Struct, StructConfig
from structtype._core import StructMeta

from .utils import temp_module


def test_class_body_struct_config():
    """Test that struct_config in class body is applied."""

    class S(Struct):
        struct_config = StructConfig(frozen=True)
        x: int

    s = S(x=1)
    assert s.x == 1
    with pytest.raises(AttributeError):
        s.x = 2


def test_struct_config_present_on_class_without_declaration():
    """struct_config is always present; defaults to {} when never declared."""

    class Plain(Struct):
        x: int

    assert hasattr(Plain, "struct_config")
    assert isinstance(Plain.struct_config, dict)
    assert Plain.struct_config == {}
    # Instance access resolves through the type
    assert Plain(1).struct_config == {}
    # The base Struct class itself
    assert Struct.struct_config == {}


def test_struct_config_present_on_instance_without_declaration():
    class Plain(Struct):
        x: int

    s = Plain(1)
    assert isinstance(s.struct_config, dict)
    assert s.struct_config == {}


def test_struct_config_undeclared_subclass_inherits_parent_view():
    """An undeclared subclass still sees the nearest declared parent dict."""

    class Base(Struct):
        struct_config = StructConfig(frozen=True, tag="base")
        x: int

    class Child(Base):
        y: int = 0

    # No own declaration: the inherited view is Base's declared dict
    assert Child.struct_config == {"frozen": True, "tag": "base"}


def test_struct_config_merge_inheritance():
    """Test that child inherits parent config and can override specific options."""

    class Base(Struct):
        struct_config = StructConfig(frozen=True, tag="base")
        x: int

    class Child(Base):
        struct_config = StructConfig(eq=False)

    # struct_config returns only what the user explicitly wrote
    assert Child.struct_config == {"eq": False}
    # __struct_config__ returns the fully-resolved config with inherited values
    assert Child.__struct_config__["frozen"] is True
    assert Child.__struct_config__["tag"] == "base"
    assert Child.__struct_config__["eq"] is False


def test_kw_only_inherits_to_new_fields():
    """Test that kw_only from parent applies to child's new fields."""

    class Base(Struct):
        struct_config = StructConfig(kw_only=True)
        x: int

    class Child(Base):
        y: int

    c = Child(x=1, y=2)
    assert c.x == 1
    assert c.y == 2
    with pytest.raises(TypeError):
        Child(1, 2)


def test_empty_struct_config_is_noop():
    """Test that child with StructConfig() inherits all from parent."""

    class Base(Struct):
        struct_config = StructConfig(frozen=True)
        x: int

    class Child(Base):
        struct_config = StructConfig()

    # struct_config returns only what the user explicitly wrote (empty dict)
    assert Child.struct_config == {}
    # __struct_config__ returns the fully-resolved config with inherited values
    assert Child.__struct_config__["frozen"] is True


def test_class_kwargs_pass_to_init_subclass():
    """Class-statement kwargs are forwarded to a user-defined __init_subclass__.

    This matches pydantic: a user hook receives the unmodified kwargs, but they
    do NOT configure the struct (config only comes from the class-body
    `struct_config` attribute)."""
    received = []

    class HookBase(Struct):
        def __init_subclass__(cls, **kwargs):
            received.append(kwargs)
            super().__init_subclass__()

    class Child(HookBase, frozen=True, tag="nope"):
        x: int = 1

    assert received == [{"frozen": True, "tag": "nope"}]
    assert Child.__struct_config__["frozen"] is False
    assert Child.__struct_config__["tag"] is None


def test_plain_struct_rejects_class_kwargs():
    """A plain Struct subclass rejects class-statement kwargs (like pydantic)."""
    with pytest.raises(TypeError, match="__init_subclass__"):

        class Bad(Struct, frozen=True):
            x: int = 1


def test_custom_metaclass_can_intercept_kwargs():
    """A custom metaclass can intercept class-statement kwargs."""
    intercepted = []

    class InterceptMeta(StructMeta):
        def __new__(mcls, name, bases, namespace, **kwargs):
            intercepted.extend(kwargs.items())
            return super().__new__(mcls, name, bases, namespace)

    class Base(Struct, metaclass=InterceptMeta):
        x: int = 1

    class Child(Base, my_option=42):
        pass

    assert ("my_option", 42) in intercepted


def test_struct_config_must_be_dict():
    """Test that passing a non-dict as struct_config raises TypeError."""
    with pytest.raises(TypeError, match="struct_config must be a dict"):

        class Bad(Struct):
            struct_config = "not a dict"


def test_custom_meta_injects_struct_config():
    """Test that a custom metaclass can use dict merge to modify struct_config."""

    class KwOnlyMeta(StructMeta):
        def __new__(mcls, name, bases, namespace, **kwargs):
            cfg = namespace.get("struct_config", StructConfig())
            namespace["struct_config"] = {**cfg, "kw_only": True}
            return super().__new__(mcls, name, bases, namespace)

    class KwOnlyBase(Struct, metaclass=KwOnlyMeta):
        struct_config = StructConfig()

    class Child(KwOnlyBase):
        x: int

    with pytest.raises(TypeError):
        Child(1)


def test_struct_meta_not_public():
    """StructMeta is an implementation detail, not public API."""
    assert not hasattr(structtype, "StructMeta")
    assert isinstance(Struct, StructMeta)
    assert issubclass(StructMeta, type)


def test_struct_meta_direct_usage():
    """Test that StructMeta can be used directly as a metaclass."""

    class CustomStruct(metaclass=StructMeta):
        x: int
        y: str

    # Verify the struct works as expected
    instance = CustomStruct(x=1, y="test")
    assert instance.x == 1
    assert instance.y == "test"
    assert isinstance(instance, CustomStruct)
    assert isinstance(CustomStruct, StructMeta)


def test_struct_meta_options():
    """Test that StructMeta properly handles struct options."""

    class CustomStruct(metaclass=StructMeta):
        struct_config = StructConfig(frozen=True)
        x: int

    # Verify options were applied
    instance = CustomStruct(x=1)
    with pytest.raises(AttributeError):
        instance.x = 2  # Should be frozen


def test_struct_meta_field_processing():
    """Test that StructMeta properly processes fields."""

    class CustomStruct(metaclass=StructMeta):
        x: int
        y: str = "default"

    # Verify struct functionality
    instance = CustomStruct(x=1)
    assert instance.x == 1
    assert instance.y == "default"

    # Check struct metadata
    assert hasattr(CustomStruct, "__struct_fields__")
    assert "x" in CustomStruct.__struct_fields__
    assert "y" in CustomStruct.__struct_fields__


def test_struct_meta_with_struct_base():
    """Test using StructMeta with Struct as a base class."""

    class CustomStruct(Struct):
        x: int
        y: str

    # Verify the struct works as expected
    instance = CustomStruct(x=1, y="test")
    assert instance.x == 1
    assert instance.y == "test"
    assert isinstance(instance, CustomStruct)
    assert isinstance(CustomStruct, StructMeta)


def test_struct_meta_validation():
    """Test that StructMeta validation works."""
    # Should raise TypeError for invalid field name
    with pytest.raises(TypeError):

        class InvalidStruct(metaclass=StructMeta):
            __dict__: int  # __dict__ is a reserved name


def test_struct_meta_with_options():
    """Test StructMeta with various options."""

    class Point(metaclass=StructMeta):
        struct_config = StructConfig(frozen=True, eq=True, order=True)
        x: int
        y: int

    p1 = Point(x=1, y=2)
    p2 = Point(x=1, y=3)

    # Test frozen
    with pytest.raises(AttributeError):
        p1.x = 10

    # Test eq - note that we need to compare fields manually
    # since equality is based on identity by default
    assert p1.x == Point(x=1, y=2).x and p1.y == Point(x=1, y=2).y
    assert p1.x == p2.x and p1.y != p2.y

    # Test order - we can't directly compare instances
    # but we can compare their field values
    assert (p1.x, p1.y) < (p2.x, p2.y)


def test_struct_meta_inheritance():
    """Test that StructMeta can be inherited in Python code."""

    class CustomMeta(StructMeta):
        """A custom metaclass that inherits from StructMeta.

        This metaclass demonstrates injecting struct_config via namespace.
        """

        _kw_only_default_settings = {}

        def __new__(mcls, name, bases, namespace, **kwargs):
            # Check for kw_only_default in kwargs (custom kwarg)
            kw_only_default = kwargs.pop("kw_only_default", None)

            if kw_only_default is not None:
                mcls._kw_only_default_settings[name] = kw_only_default
            else:
                for base in bases:
                    base_name = base.__name__
                    if base_name in mcls._kw_only_default_settings:
                        kw_only_default = mcls._kw_only_default_settings[base_name]
                        break

                # Inject kw_only into struct_config via namespace
                if kw_only_default is not None:
                    cfg = namespace.get("struct_config", StructConfig())
                    if "kw_only" not in cfg:
                        namespace["struct_config"] = {**cfg, "kw_only": kw_only_default}

            return super().__new__(mcls, name, bases, namespace, **kwargs)

    # Test basic functionality - without kw_only_default
    class SimpleModel(metaclass=CustomMeta):
        x: int
        y: str

    # Verify the class was created correctly
    assert isinstance(SimpleModel, CustomMeta)
    assert issubclass(CustomMeta, StructMeta)

    # Test creating an instance with positional arguments (should work)
    instance = SimpleModel(1, "test")
    assert instance.x == 1
    assert instance.y == "test"

    # Test setting kw_only_default=True via custom kwarg
    class KwOnlyBase(metaclass=CustomMeta, kw_only_default=True):
        struct_config = StructConfig()
        """Base class that sets kw_only_default=True"""

    # Test a simple child class, should inherit kw_only_default
    class SimpleChild(KwOnlyBase):
        x: int

    # Should only allow keyword arguments
    with pytest.raises(TypeError):
        SimpleChild(1)

    class BadFieldOrder(KwOnlyBase):
        x: int = 0
        y: int

    BadFieldOrder(y=10)

    # Create instance with keyword arguments
    child = SimpleChild(x=1)
    assert child.x == 1

    # Test overriding inherited kw_only_default with explicit struct_config
    class NonKwOnlyChild(KwOnlyBase):
        struct_config = StructConfig(kw_only=False)
        x: int

    # Should allow positional arguments
    non_kw_child = NonKwOnlyChild(1)
    assert non_kw_child.x == 1

    # Test independent class, not inheriting kw_only_default
    class IndependentModel(metaclass=CustomMeta):
        x: int
        y: str

    # Should allow positional arguments
    independent = IndependentModel(1, "test")
    assert independent.x == 1
    assert independent.y == "test"

    # Test that kw_only_default values are correctly passed
    assert "KwOnlyBase" in CustomMeta._kw_only_default_settings
    assert CustomMeta._kw_only_default_settings["KwOnlyBase"] is True


def test_struct_meta_subclass_functions():
    """Test if structs created by StructMeta subclasses support various function operations."""

    # Define a custom metaclass
    class CustomMeta(StructMeta):
        """Custom metaclass that inherits from StructMeta"""

    # Use the custom metaclass to create a struct class
    class CustomStruct(metaclass=CustomMeta):
        x: int
        y: str
        z: float = 3.14

    # Create an instance
    obj = CustomStruct(x=1, y="test")
    assert obj.x == 1
    assert obj.y == "test"
    assert obj.z == 3.14

    # Test nested structs
    class NestedStruct(metaclass=CustomMeta):
        inner: CustomStruct
        name: str

    nested = NestedStruct(inner=obj, name="nested")
    assert nested.inner.x == 1
    assert nested.inner.y == "test"
    assert nested.name == "nested"


def test_struct_meta_subclass_inheritance():
    """Test multi-level inheritance of StructMeta subclasses."""

    # Define the first level custom metaclass
    class BaseMeta(StructMeta):
        """Base custom metaclass"""

    # Define the second level custom metaclass
    class DerivedMeta(BaseMeta):
        """Derived custom metaclass"""

    # Use the second level custom metaclass to create a struct class
    class DerivedStruct(metaclass=DerivedMeta):
        a: int
        b: str

    # Create an instance
    obj = DerivedStruct(a=42, b="derived")
    assert obj.a == 42
    assert obj.b == "derived"


def test_struct_meta_subclass_with_encoder():
    """Test compatibility of structs created by StructMeta subclasses with encoders."""

    # Define a custom metaclass
    class EncoderMeta(StructMeta):
        """Custom metaclass for testing encoders"""

    # Use the custom metaclass to create a struct class
    class EncoderStruct(metaclass=EncoderMeta):
        id: int
        name: str
        tags: list[str] = []

    # Create an instance
    obj = EncoderStruct(id=123, name="test")

    # Test JSON encoding and decoding
    json_bytes = _json_encode(obj)
    decoded = _json_decode(json_bytes, type=EncoderStruct)

    assert decoded.id == 123
    assert decoded.name == "test"
    assert decoded.tags == []

    # Test encoding and decoding with nested structs
    class Container(metaclass=EncoderMeta):
        item: EncoderStruct
        count: int

    container = Container(item=obj, count=1)
    json_bytes = _json_encode(container)
    decoded = _json_decode(json_bytes, type=Container)

    assert decoded.count == 1
    assert decoded.item.id == 123
    assert decoded.item.name == "test"


def test_structmeta_abcmeta_mixed_behaves_like_abc():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class IntegerStructBase(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def to_integer(self) -> int: ...

        @classmethod
        @abstractmethod
        def from_integer(cls, val: int) -> "IntegerStructBase": ...

    class ConcreteIntStruct(IntegerStructBase):
        val: int

        def to_integer(self) -> int:
            return self.val << 2

        @classmethod
        def from_integer(cls, val: int) -> "ConcreteIntStruct":
            return cls(val)

    # Abstract base cannot be instantiated when there are abstract methods
    with pytest.raises(
        TypeError,
        match=(
            r"^Can't instantiate abstract class IntegerStructBase without an "
            r"implementation for abstract methods 'from_integer', 'to_integer'$"
        ),
    ):
        IntegerStructBase()

    # Concrete subclass is fine when all abstract methods are implemented
    obj = ConcreteIntStruct(1)
    assert obj.to_integer() == 4

    # ABC semantics: issubclass / isinstance must work and not raise
    assert issubclass(ConcreteIntStruct, IntegerStructBase)
    assert isinstance(obj, IntegerStructBase)

    # structtype roundtrip still works
    encoded = _json_encode(obj)
    decoded = _json_decode(encoded, type=ConcreteIntStruct)
    assert decoded == obj

    # Repeated checks must continue working (no latent _abc_impl issues)
    for _ in range(5):
        assert issubclass(ConcreteIntStruct, IntegerStructBase)
        assert isinstance(obj, IntegerStructBase)


def test_structmeta_abcmeta_intermediate_still_abstract_and_message():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class IntegerStructBase(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def to_integer(self) -> int: ...

        @classmethod
        @abstractmethod
        def from_integer(cls, val: int) -> "IntegerStructBase": ...

    class Intermediate(IntegerStructBase):
        # Implement only one of the abstract methods
        @classmethod
        def from_integer(cls, val: int) -> "Intermediate":
            return cls()

    # Intermediate remains abstract: only to_integer is missing
    with pytest.raises(
        TypeError,
        match=(
            r"^Can't instantiate abstract class Intermediate without an "
            r"implementation for abstract method 'to_integer'$"
        ),
    ):
        Intermediate()


def test_structmeta_abcmeta_single_abstract_method_message():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class SingleAbstract(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def only(self) -> int: ...

    with pytest.raises(
        TypeError,
        match=(
            r"^Can't instantiate abstract class SingleAbstract without an "
            r"implementation for abstract method 'only'$"
        ),
    ):
        SingleAbstract()


def test_structmeta_abcmeta_mixed_reverse_order():
    class IntegerStructMeta(ABCMeta, StructMeta):
        pass

    class IntegerStructBase(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def to_integer(self) -> int: ...

        @classmethod
        @abstractmethod
        def from_integer(cls, val: int) -> "IntegerStructBase": ...

    class ConcreteIntStruct(IntegerStructBase):
        val: int

        def to_integer(self) -> int:
            return self.val + 1

        @classmethod
        def from_integer(cls, val: int) -> "ConcreteIntStruct":
            return cls(val)

    obj = ConcreteIntStruct(10)

    assert issubclass(ConcreteIntStruct, IntegerStructBase)
    assert isinstance(obj, IntegerStructBase)

    encoded = _json_encode(obj)
    decoded = _json_decode(encoded, type=ConcreteIntStruct)
    assert decoded == obj


def test_structmeta_abcmeta_mixed_supports_register():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class IntegerStructBase(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def to_integer(self) -> int: ...

        @classmethod
        @abstractmethod
        def from_integer(cls, val: int) -> "IntegerStructBase": ...

    class OtherStruct(Struct):
        val: int

    # Register a non-subclass as a virtual subclass
    IntegerStructBase.register(OtherStruct)

    other = OtherStruct(5)

    # Virtual subclassing should work
    assert issubclass(OtherStruct, IntegerStructBase)
    assert isinstance(other, IntegerStructBase)

    # structtype usage should still be fine
    encoded = _json_encode(other)
    decoded = _json_decode(encoded, type=OtherStruct)
    assert decoded == other


def test_plain_struct_not_treated_as_abc():
    class Plain(Struct):
        x: int

    obj = Plain(1)

    # Normal structtype behaviour works
    encoded = _json_encode(obj)
    decoded = _json_decode(encoded, type=Plain)
    assert decoded == obj

    # Sanity: Plain should not suddenly be an ABC
    # (we don't rely on _abc_impl directly, but this is a cheap guard)
    assert not any(
        base.__module__ == "abc" and base.__name__ == "ABC" for base in Plain.__mro__
    )


def test_structmeta_abcmeta_mixed_nested_subclass():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class IntegerStructBase(Struct, metaclass=IntegerStructMeta):
        @abstractmethod
        def to_integer(self) -> int: ...

        @classmethod
        @abstractmethod
        def from_integer(cls, val: int) -> "IntegerStructBase": ...

    class Intermediate(IntegerStructBase):
        @classmethod
        def from_integer(cls, val: int) -> "Intermediate":
            return cls()

    class Concrete(Intermediate):
        val: int

        def to_integer(self) -> int:
            return self.val

        @classmethod
        def from_integer(cls, val: int) -> "Concrete":
            return cls(val)

    obj = Concrete(7)

    assert issubclass(Concrete, IntegerStructBase)
    assert isinstance(obj, IntegerStructBase)
    assert isinstance(obj, Intermediate)


def test_structmeta_abcmeta_with_no_abstract_methods_is_concrete():
    class IntegerStructMeta(StructMeta, ABCMeta):
        pass

    class ConcreteBase(Struct, metaclass=IntegerStructMeta):
        # no @abstractmethod
        def foo(self) -> int:
            return 1

    # Should be instantiable (no TypeError)
    obj = ConcreteBase()
    assert obj.foo() == 1

    # And should not be considered abstract
    assert getattr(ConcreteBase, "__abstractmethods__", frozenset()) in (
        frozenset(),
        set(),
    )


def test_struct_abc_via_init_subclass_and__abc_init():
    class ABCStruct(Struct):
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__(**kwargs)
            _abc_init(cls)

    class Base(ABCStruct):
        @abstractmethod
        def foo(self) -> int: ...

    # Base is abstract; instantiation should fail
    with pytest.raises(
        TypeError,
        match=r"Can't instantiate abstract class Base without an implementation for abstract method 'foo'",
    ):
        Base()

    class Concrete(Base):
        x: int

        def foo(self) -> int:
            return self.x

    c = Concrete(5)
    assert c.foo() == 5


def test_struct_meta_pattern_ref_leak():
    # ensure that we're not keeping around references to re.Pattern longer than necessary
    # see https://github.com/tds333/structtype/pull/899 for details

    # clear cache to get a baseline
    re.purge()

    # use a random string to create a pattern, to ensure there can never be an overlap
    # with any cached pattern
    pattern_string = secrets.token_hex()
    structtype.StrConstraint(pattern=pattern_string)
    # purge cache and gc again
    re.purge()
    gc.collect()
    # there shouldn't be an re.Pattern with our pattern any more. if there is, it's
    # being kept alive by some reference
    assert not any(
        o
        for o in gc.get_objects()
        if isinstance(o, re.Pattern) and o.pattern == pattern_string
    )


def test_struct_config_spec_constructor_and_unsets():
    cfg = StructConfig(frozen=True, order=True, tag="x", kw_only=True, rename="camel")
    assert cfg["frozen"] is True
    assert cfg["order"] is True
    assert cfg["tag"] == "x"
    assert cfg["kw_only"] is True
    assert cfg["rename"] == "camel"
    assert "eq" not in cfg
    assert "check_types_on_init" not in cfg
    assert "forbid_unknown_fields" not in cfg
    assert "omit_defaults" not in cfg
    assert "repr_omit_defaults" not in cfg
    assert "array_like" not in cfg
    assert "weakref" not in cfg
    assert "dict" not in cfg
    assert "cache_hash" not in cfg
    assert "tag_field" not in cfg


def test_struct_config_dict_merge():
    cfg = {**StructConfig(frozen=True), "order": True}
    assert cfg["frozen"] is True
    assert cfg["order"] is True
    assert "eq" not in cfg

    cfg2 = {**StructConfig(frozen=True, tag="a"), "tag": "b", "order": True}
    assert cfg2["frozen"] is True
    assert cfg2["tag"] == "b"
    assert cfg2["order"] is True


def test_struct_config_class_attribute_matches_view():
    class S(Struct):
        struct_config = StructConfig(frozen=True)
        x: int

    # struct_config returns the original dict the user wrote
    assert isinstance(S.struct_config, dict)
    assert S.struct_config == {"frozen": True}
    # Instance access returns the same dict (via type)
    assert isinstance(S(1).struct_config, dict)
    assert S(1).struct_config == {"frozen": True}


def test_struct_config_view_exposes_rename():
    class S(Struct):
        struct_config = StructConfig(rename="camel")
        my_field: int

    cfg = S.__struct_config__
    assert cfg["rename"] == "camel"


def test_many_literal_types_collect_cleanly():
    """Hammering distinct Literal[...] annotations forces type-node cache
    churn; creation and collection must not leak or crash the GC."""
    import gc
    from typing import Literal as Lit  # noqa: F401  (used via generated source)

    for i in range(300):
        src = (
            "from typing import Literal\n"
            "from structtype import Struct\n"
            f"class L{i}(Struct):\n"
            f"    v: Literal[{i}, 'x{i}'] = {i}\n"
        )
        with temp_module(src) as mod:
            cls = getattr(mod, f"L{i}")
            assert cls(v=i).v == i
            del cls
        if i % 50 == 0:
            gc.collect()
    gc.collect()


def test_tag_field_conflicts_with_real_field():
    from structtype import StructConfig as _SC

    with pytest.raises(ValueError, match="conflicts with an existing field"):

        class Conflict(structtype.Struct):
            struct_config = _SC(tag=True, tag_field="a")
            a: int


def test_float_valued_enum_rejected_at_decode():
    import enum as _enum

    class FloatEnum(_enum.Enum):
        X = 1.5

    cls = type(
        "UsesFloatEnum", (structtype.Struct,), {"__annotations__": {"v": FloatEnum}}
    )
    with pytest.raises(TypeError, match="all str or all int values"):
        cls.struct_validate_json(b'{"v": 1.5}')


# --- Field shadowing warnings -----------------------------------------------
# A field may shadow an inherited attribute (struct_* methods, mixin dunders,
# parent methods); it warns at class creation but remains fully allowed.


@pytest.mark.parametrize(
    "field_name", ["struct_dump", "struct_validate", "struct_config"]
)
def test_shadow_known_struct_member_warns(field_name):
    """Shadowing a known struct member warns but still creates the class."""
    # Bare annotations: a class-body *value* named `struct_config` would be
    # consumed as the config spec by the metaclass instead of as a default.
    with pytest.warns(UserWarning, match="shadows"):
        cls = type("Shadowed", (Struct,), {"__annotations__": {field_name: int}})
    # The class exists and the shadowing field was registered.
    assert field_name in cls.__struct_fields__


def test_shadow_struct_method_still_allows_overwrite():
    """Warning only: the field wins over the method, so calls raise TypeError."""
    with pytest.warns(UserWarning, match="struct_dump"):

        class S(Struct):
            struct_dump: int = 0

    s = S()
    assert s.struct_dump == 0
    with pytest.raises(TypeError, match="not callable"):
        s.struct_dump()


def test_no_shadow_warning_struct_prefix_field():
    """A struct_ prefix without a known member behind it is silent."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class S(Struct):
            struct_custom: int = 0
            struct_type: int = 1

    assert S(struct_custom=1, struct_type=2).struct_custom == 1


def test_no_shadow_warning_parent_method():
    """Overwriting a parent method with a field is normal Python: silent."""

    class Parent(Struct):
        def helper(self):
            return "method"

    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class Child(Parent):
            helper: int = 5

    assert Child().helper == 5


def test_no_shadow_warning_replace_dunder():
    """Only known struct_* member names warn; mixin dunders stay silent."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class S(Struct):
            __replace__: int = 0

    assert S().__replace__ == 0


def test_no_shadow_warning_object_dunder():
    """object-level dunders like __str__ are ordinary Python attributes."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class S(Struct):
            __str__: int = 0

    assert S().__str__ == 0


def test_no_shadow_warning_child_redeclares_parent_field():
    """Re-declaring an inherited struct field is normal overriding, not shadowing."""

    class Parent(Struct):
        x: int = 1

    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class Child(Parent):
            x: int = 2

    assert Child().x == 2


def test_no_shadow_warning_clean_struct():
    """A struct with no shadowing fields creates without any warnings."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        class S(Struct):
            x: int = 0
            name: str = "a"

    assert S(name="b").name == "b"


def test_shadow_warning_escalates_via_filter():
    """A warnings filter set to 'error' turns the warning into a hard failure."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        with pytest.raises(UserWarning, match="shadows"):

            class S(Struct):
                struct_dump: int = 0


def test_struct_unhashable_module_raises():
    with pytest.raises(TypeError):

        class S(Struct):
            __module__ = []
            x: int


def test_classvar_string_annotation_module_not_loaded():
    with pytest.raises(KeyError, match="is not loaded"):

        class Ex(Struct):
            __module__ = "not_a_loaded_module"
            cv: "ClassVar[int]" = 1


def test_classvar_string_annotation_unhashable_module():
    with pytest.raises(TypeError, match="unhashable"):

        class Ex(Struct):
            __module__ = []
            cv: "ClassVar[int]" = 1
