Usage
=====


Structs are defined by subclassing from `structtype.Struct` and annotating the
types of individual fields. Default values can also be provided.
Here we define a struct representing a user, with one
required field and two optional fields. One using None as default and another
an empty set. (mutable defaults are automatically wrapped internally in a factory)

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class User(Struct):
    ...     """A struct describing a user"""
    ...     name : str
    ...     email : str | None = None
    ...     groups : set[str] = set()

- ``name`` is a *required* field expecting a `str`

- ``email`` is an *optional* field expecting a `str` or `None`, defaulting to
  `None` if no value is provided.

- ``groups`` is an *optional* field expecting a `set` of `str`. If no value is
  provided, it defaults to the empty set.

Struct types automatically generate a few methods based on the provided type
annotations:

- ``__init__``
- ``__repr__`` (to support repr(...))
- ``__copy__`` (to support copy(...))
- ``__replace__`` (to support replace(...))
- ``__eq__`` & ``__ne__``
- ``__match_args__`` (for `pattern matching`_)
- ``__rich_repr__`` (for pretty printing support with rich_)

.. code-block:: python

    >>> alice = User("alice", groups={"admin", "engineering"})

    >>> alice
    User(name='alice', email=None, groups={'admin', 'engineering'})

    >>> bob = User("bob", email="bob@company.com")

    >>> bob
    User(name='bob', email='bob@company.com', groups=set())

    >>> alice.name
    "alice"

    >>> bob.groups
    set()

    >>> alice == bob
    False

    >>> alice == User("alice", groups={"admin", "engineering"})
    True

Note that it is forbidden to override ``__init__`` / ``__new__`` in a struct
definition, but other methods can be overridden or added as needed. If you need
to customize the generated ``__init__``, see :ref:`struct-post-init`.

The struct fields are available via the ``__struct_fields__`` attribute (a
tuple of the fields in argument order ) if you need them. Here we add a method
for converting a struct to a dict.

.. code-block:: python

    >>> class Point(Struct):
    ...     """A point in 2D space"""
    ...     x : float
    ...     y : float
    ...
    ...     def to_dict(self):
    ...         return {f: getattr(self, f) for f in self.__struct_fields__}
    ...

    >>> p = Point(1.0, 2.0)

    >>> p.to_dict()
    {"x": 1.0, "y": 2.0}




Default Values
--------------

Struct fields may be given default values, which are used if no value is
provided to ``__init__``, or when decoding a message. Default values are
configured as part of a Struct definition by assigning them after a field's
type annotation.

.. code-block:: python

    >>> from structtype import Struct, Factory
    >>> import uuid

    >>> fixed_uuid = uuid.UUID("f63219d5-e9ca-4ae8-afd0-cba30e84222d")

    >>> class Example(Struct):
    ...     a: int = 1
    ...     b: uuid.UUID = Factory(lambda: fixed_uuid)
    ...     c: list[int] = []

    >>> Example()
    Example(a=1, b=UUID('f63219d5-e9ca-4ae8-afd0-cba30e84222d'), c=[])

    >>> Example(a=2)
    Example(a=2, b=UUID('f63219d5-e9ca-4ae8-afd0-cba30e84222d'), c=[])

    >>> Example().c is Example().c  # new list instance used each time
    False

Default values may be one of 3 kinds:

- A "static" default value. Here the same default value is used for all
  instances. These are specified by assigning the default value itself as part
  of the field definition (as in ``a`` above). Most default values will be of
  this variety.

- A "dynamic" default value. Here a new default value is used for every
  instance. These are specified by wrapping a 0-argument callable in
  `structtype.Factory` as the class-body default (as in ``b`` above). This
  function will be called as needed to create a new default value per instance.
  These are mainly useful for occasions where you need dynamic defaults, or
  when a default value is a mutable object that you don't want to share between
  all instances of the struct (a `common gotcha
  <https://docs.python-guide.org/writing/gotchas/#mutable-default-arguments>`_
  in Python). Note that since the ``Factory`` callables take no
  arguments, you might need to make use of a lambda_ or `functools.partial` to
  forward any additional parameters needed to the default factory.

- Builtin *empty* mutable collections (``[]``, ``{}``, ``set()``, and
  ``bytearray()``) may be used as default values (as in ``c`` above). Since
  defaults of these types are so common, they are "syntactic sugar" for
  ``Factory(list)`` and friends, avoiding accidental sharing of mutable values.
  A default of ``[]`` is identical to a default of ``Factory(list)``, with a
  new list instance used each time. Specifying a non-empty mutable collection
  (e.g. ``[1, 2, 3]``) as a default value will cause the struct definition to
  error; wrap a callable in ``Factory`` in this case.

.. _struct-post-init:

Post-Init Processing
--------------------

If a struct type defines a ``__post_init__(self)`` method, this will be called
at the end of the generated ``__init__`` method. It has the same semantics as the
``dataclasses`` method `of the same name
<https://docs.python.org/3/library/dataclasses.html#post-init-processing>`__.
This method may be useful for adding additional logic to the init (such as
custom validation).

In addition to in ``__init__``, the ``__post_init__`` hook is also called when:

- Decoding into a struct type (e.g. ``MyStruct.struct_validate_json(...)``)
- Converting into a struct type (e.g. ``MyStruct.struct_validate(...)``)

In these cases any `TypeError` or `ValueError` exceptions raised by this method
will be considered "user facing" and converted into a `structtype.ValidationError`
with additional context. All other exceptions will be raised directly.

For :ref:`frozen <struct-frozen>` structs, fields may not be assigned directly,
even inside ``__post_init__``. To derive a field value from the constructor
arguments before the instance becomes immutable, use `object.__setattr__`:

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Circle(Struct):
    ...     struct_config = StructConfig(frozen=True)
    ...     radius: float
    ...     area: float = 0.0
    ...
    ...     def __post_init__(self):
    ...         object.__setattr__(self, "area", 3.14159 * self.radius ** 2)

    >>> Circle(2.0)
    Circle(radius=2.0, area=12.56636)

    >>> c = Circle(2.0)
    >>> c.radius = 5.0  # frozen structs are immutable
    Traceback (most recent call last):
        ...
    AttributeError: immutable type: 'Circle'

Note that ``__post_init__`` can't be used to *supply* a required field — a
field without a default is rejected by the generated ``__init__`` before
``__post_init__`` runs. Fields that are already set (required or optional) may
still be overwritten with `object.__setattr__`.

.. note::

    Calling `object.__setattr__` on a ``Struct`` instance requires Python 3.13+;
    on Python 3.11-3.12 it raises a `TypeError`. If you need to derive
    frozen-struct fields from constructor arguments on those versions, compute
    the values in a helper function and pass them to the constructor instead.

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class Interval(Struct):
    ...     low: float
    ...     high: float
    ...
    ...     def __post_init__(self):
    ...         if self.low > self.high:
    ...             raise ValueError("`low` may not be greater than `high`")

    >>> Interval(1, 2)  # valid interval
    Interval(low=1, high=2)

    >>> Interval(2, 1)  # invalid interval
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
      File "<stdin>", line 6, in __post_init__
    ValueError: `low` may not be greater than `high`

    >>> Interval.struct_validate_json(b'{"low": 2, "high": 1}')  # invalid interval from JSON
    Traceback (most recent call last):
      File "<stdin>", line 6, in __post_init__
    ValueError: `low` may not be greater than `high`

    The above exception was the direct cause of the following exception:

    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: `low` may not be greater than `high`

.. _struct-field-ordering:

Field Ordering
--------------

When defining a new struct type, fields are stored in the order they're defined
(keyword-only fields are reordered later; see below). This is nice for
readability since the generated ``__init__`` matches the field order.

.. code-block:: python

    class Example(Struct):
        a: str
        b: int = 0

The generated ``__init__()`` for ``Example`` looks like:

.. code-block:: python

    def __init__(self, a: str, b: int = 0):

One consequence of this is that you can't put fields without defaults after
fields with defaults, since the Python VM doesn't allow keyword arguments
before positional arguments. The following struct definition will error:

.. code-block:: python

   >>> class Invalid(Struct):
   ...     a: str = ""
   ...     b: int  # oop, no default!
   Traceback (most recent call last):
     File "<stdin>", line 1, in <module>
   TypeError: Required field 'b' cannot follow optional fields. Either reorder
   the struct fields, or set `kw_only=True` in the struct definition.

Thankfully the error message includes some solutions:

- Reorder the struct fields, putting all required fields before all optional
  fields.

- Set ``kw_only=True`` in the struct definition. This option makes all fields
  defined on the struct `keyword-only parameters`_.

Keyword-only parameters have no such restriction; required and optional
parameters can be mixed in any order.

.. code-block:: python

   >>> from structtype import StructConfig

   >>> class Example(Struct):
   ...     struct_config = StructConfig(kw_only=True)
   ...     a: str = ""
   ...     b: int  # this is fine with kw_only=True

   >>> Example(a="example", b=123)
   Example(a='example', b=123)

Note that the ``kw_only`` setting only affects fields declared in that class
body, not fields inherited from a base or declared in a subclass. This means
you can define keyword-only parameters on a base class then add positional
parameters in a subclass. All keyword-only parameters are reordered to go after
all positional fields.

.. code-block:: python

   >>> from structtype import Struct, StructConfig

   >>> class Base(Struct):
   ...     struct_config = StructConfig(kw_only=True)
   ...     a: str = ""
   ...     b: int

   >>> class Subclass(Base):
   ...     c: float
   ...     d: bytes = b""

The generated ``__init__()`` for ``Subclass`` looks like:

.. code-block:: python

    def __init__(self, c: float, d: bytes = b"", *, a: str, b: int = 0):

The field ordering rules for ``Struct`` types are identical to those for
`dataclasses`, see the `dataclasses docs <dataclasses>`_ for more information.

Class Variables
---------------

Like `dataclasses`, `structtype.Struct` types will exclude any attribute
annotations wrapped in `typing.ClassVar` from their fields.

.. code-block:: python

   >>> from structtype import Struct, Field

   >>> from typing import ClassVar

   >>> class Example(Struct):
   ...     x: int
   ...     a_class_variable: ClassVar[int] = 2

   >>> Example.a_class_variable
   2

   >>> Example(1)  # only `x` is counted as a field
   Example(x=1)

Note that if using `PEP 563`_ "postponed evaluation of annotations" (e.g.
``from __future__ import annotations``) only the following spellings will work:

- ``ClassVar`` or ``ClassVar[<type>]``
- ``typing.ClassVar`` or ``typing.ClassVar[<type>]``

Importing ``ClassVar`` or ``typing`` under an aliased name (e.g. ``import
typing as typ`` or ``from typing import ClassVar as CV``) will not be properly
detected.

Type Validation
---------------

Unlike some other libraries (e.g. pydantic_), the type annotations on a
`structtype.Struct` class are not checked at runtime during normal use. Types are
only checked when *decoding* a serialized message when using
:ref:`typed decoding <typed-decoding>`.

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class Point(Struct):
    ...     x: float
    ...     y: float

    >>> # Improper types in *your* code aren't checked at runtime
    ... Point(x=1, y="oops")
    Point(x=1, y='oops')

    >>> # Improper types when decoding *are* checked at runtime
    ... Point.struct_validate_json(b'{"x": 1.0, "y": "oops"}')
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: Expected `float`, got `str` - at `$.y`

This is intentional. Static type checkers like mypy_/pyright_ work well with
``structtype``, and can be used to catch bugs without ever running your code. When
possible, static tools or unit tests should be preferred over adding expensive
runtime checks which slow down every ``__init__`` call.

Generic aliases follow the same dataclass model. For
``class Box[T](Struct): value: T``, ``Box[int]`` is a typing alias rather than
a specialized class: :func:`structtype.fields`, :func:`structtype.json_schema`,
and :class:`structtype.StructAdapter` resolve the type parameter, while
construction and the ``struct_*`` methods operate on ``Box`` and do not
enforce it. Use ``StructAdapter(Box[int])`` when runtime enforcement is
required.

Default values are not validated when the class is created. They are trusted
unless ``check_types_on_init=True`` is configured, in which case a bad default
raises ``ValidationError`` when an instance is constructed.

The input(s) to your programs however cannot be checked statically, as they
aren't known until runtime. As such, ``structtype`` does perform type validation
when decoding messages (provided an expected decode type is provided). This
validation is fast enough that it is *negligible in cost* - there is no added
performance benefit when not using it. In fact, in most cases it's faster to
decode a message into a type validated `structtype.Struct` than into an untyped
`dict`.

You can also validate an existing struct instance at any time using
``struct_check_types``:

.. code-block:: python

    >>> p = Point(1.0, 2.0)
    >>> p.x = "bad"               # silently accepted at runtime
    >>> p.struct_check_types()          # → ValidationError: Expected `float`, got `str`

.. note::

    ``struct_check_types`` never modifies the struct — it only validates.

    ``struct_check_types`` is a **pure type check**: if a custom-typed
    field's value is not already an instance of the declared type, a
    ``ValidationError`` is raised immediately. ``Validator`` loaders and
    protocol fallbacks (``struct_validate``/``model_validate`` methods)
    are **not** called — use ``struct_validate`` or
    ``struct_validate_json`` when you need conversion.

    Any annotated ``Constraint`` **is** called on correctly-typed values.

    ``struct_validate`` is a conversion API. For dict or JSON input it validates
    types and constraints while converting. When passed an already-constructed
    instance of the target type, it returns that instance unchanged without
    re-running type checks or constraints. Use ``struct_check_types`` to verify
    an existing instance.

    Validation is recursive: nested structs, dataclasses, ``NamedTuple`` and
    ``TypedDict`` values and the contents of containers are checked, with
    errors carrying the failing path. Optional container fields and ``UNSET``
    values are accepted, and cyclic values raise ``RecursionError``. See
    :ref:`struct-check-types-on-init` for details.


Pattern Matching
----------------

`structtype.Struct` types can be used in `pattern matching`_
blocks. Replicating an example from `PEP 636`_:

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class Point(Struct):
    ...     x: float
    ...     y: float

    >>> def where_is(point):
    ...     match point:
    ...         case Point(0, 0):
    ...             print("Origin")
    ...         case Point(0, y):
    ...             print(f"Y={y}")
    ...         case Point(x, 0):
    ...             print(f"X={x}")
    ...         case Point():
    ...             print("Somewhere else")
    ...         case _:
    ...             print("Not a point")

    >>> where_is(Point(0, 6))
    "Y=6"


.. _struct-equality-and-order:

Equality and Order
------------------

By default struct types define an ``__eq__`` method based on the type
definition. This enables support for equality comparisons. Additionally, you
may configure ``order=True`` to make a struct type *orderable* through
generation of ``__lt__``, ``__le__``, ``__gt__``, and ``__ge__`` methods. These
methods compare and order instances of a struct type the same as if they were
tuples of their field values (in definition order).

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Point(Struct):
    ...     struct_config = StructConfig(order=True)
    ...     x: float
    ...     y: float

    >>> Point(1, 2) == Point(1, 2)
    True

    >>> Point(1, 2) < Point(3, 4)
    True


In *rare* instances you may opt to disable generation of the ``__eq__`` method
by configuring ``eq=False``.  Equality checks will then fall back to *identity
comparisons*, where the only value a struct instance of that type will compare
equal to is itself.

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Point(Struct):
    ...     struct_config = StructConfig(eq=False)
    ...     x: float
    ...     y: float


    >>> p = Point(1, 2)

    >>> p == Point(1, 2)
    False

    >>> p == p  # identity comparison only
    True


.. _struct-frozen:

Frozen Instances
----------------

A struct type can optionally be marked as "frozen" by specifying
``frozen=True``. This disables modifying attributes after initialization, and
adds a ``__hash__`` method to the class definition. Note that for the
``__hash__`` to work, all fields on the struct must also be hashable.

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Point(Struct):
    ...     struct_config = StructConfig(frozen=True)
    ...     """This struct is immutable & hashable"""
    ...     x: float
    ...     y: float
    ...

    >>> p = Point(1.0, 2.0)

    >>> {p: 1}  # frozen structs are hashable, and can be keys in dicts
    {Point(1.0, 2.0): 1}

    >>> p.x = 2.0  # frozen structs cannot be modified after creation
    Traceback (most recent call last):
        ...
    AttributeError: immutable type: 'Point'

Mutable structs store fields in slots, like ``slots=True`` dataclasses.
``del obj.field`` clears the underlying slot; subsequent reads, ``repr()``,
and ``struct_dump()`` raise ``AttributeError: Struct field 'field' is unset``.
Frozen structs reject deletion just like assignment.


.. _struct-tagged-unions:

Tagged Unions
-------------

By default a serialized struct only contains information on the *values*
present in the struct instance - no information is serialized noting which
struct type corresponds to the message. Instead, the user is expected to
know the type the message corresponds to, and pass that information
appropriately to the decoder.

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class Get(Struct):
    ...     key: str

    >>> msg = Get("my key").struct_dump_json()

    >>> msg  # No type information present in the message
    b'{"key":"my key"}'

    >>> Get.struct_validate_json(msg)
    Get(key='my key')

In most cases this works well - schemas are often simple and each value may
only correspond to at most one Struct type. However, sometimes you may have a
message (or a field in a message) that may contain one of a number of different
structured types. In this case we need some way to determine the type of the
message from the message itself!

``structtype`` handles this through the use of `Tagged Unions`_. A new field (the
"tag field") is added to the serialized representation of all struct types in
the union. Each struct type associates a different value (the "tag") with this
field. When the decoder encounters a tagged union it decodes the tag first and
uses it to determine the type to use when decoding the rest of the object. This
process is efficient and makes determining the type of a serialized message
unambiguous.

The quickest way to enable tagged unions is to set ``tag=True`` when defining
every struct type in the union. In this case ``tag_field`` defaults to
``"type"``, and ``tag`` defaults to the struct's qualname (e.g. ``"Get"`` for a
top-level class).

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Field

    >>> from typing import Union

    >>> # Pass in ``tag=True`` to tag the structs using the default configuration
    ... class Get(Struct):
    ...     struct_config = StructConfig(tag=True)
    ...     key: str

    >>> class Put(Struct):
    ...     struct_config = StructConfig(tag=True)
    ...     key: str
    ...     val: str

    >>> msg = Get("my key").struct_dump_json()

    >>> msg  # "type" is the tag field, "Get" is the tag
    b'{"type":"Get","key":"my key"}'

    >>> from structtype import StructAdapter

    >>> adapter = StructAdapter(Get | Put)

    >>> # The tag value is used to determine the message type
    ... adapter.struct_validate_json(b'{"type": "Put", "key": "my key", "val": "my val"}')
    Put(key='my key', val='my val')

    >>> adapter.struct_validate_json(b'{"type": "Get", "key": "my key"}')
    Get(key='my key')

    >>> # A tagged union can also contain non-struct types.
    ... adapter = StructAdapter(Get | Put | int)
    >>> adapter.struct_validate_json(b'123')
    123

If you want to change this behavior to use a different tag field and/or value,
you can further configure things through the ``tag_field`` and ``tag`` kwargs.
A struct's tagging configuration is determined as follows.

- If ``tag`` and ``tag_field`` are ``None`` (the default), or ``tag=False``,
  then the struct is considered "untagged". The struct is serialized with only
  its standard fields, and cannot participate in ``Union`` types with other
  structs.

- If either ``tag`` or ``tag_field`` are non-None, then the struct is
  considered "tagged". The struct is serialized with an additional field (the
  ``tag_field``) mapping to its corresponding ``tag`` value. It can participate
  in ``Union`` types with other structs, provided they all share the same
  ``tag_field`` and have unique ``tag`` values.

- If a struct is tagged, ``tag_field`` defaults to ``"type"`` if not provided
  or inherited. This can be overridden by passing a tag field explicitly (e.g.
  ``tag_field="kind"``). Note that ``tag_field`` must not conflict with any
  other field names in the struct, and must be the same for all struct types in
  a union.

- If a struct is tagged, ``tag`` defaults to the class qualname (e.g.
  ``"Get"`` for a top-level class) if not provided or inherited. This can be
  overridden by passing a string (or less commonly an integer) value explicitly
  (e.g. ``tag="get"``).  ``tag`` can also be passed a callable that takes the
  class qualname and returns a valid tag value (e.g. ``tag=str.lower``). Note
  that tag values must be unique for all struct types in a union, and ``str``
  and ``int`` tag types cannot both be used within the same union.

If you like subclassing, both ``tag_field`` and ``tag`` are inheritable by
subclasses, allowing configuration to be set once on a base class and reused
for all struct types you wish to tag.

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Field

    >>> from typing import Union

    >>> # Create a base class for tagged structs, where:
    ... # - the tag field is "op"
    ... # - the tag is the class qualname lowercased
    ... class TaggedBase(Struct):
    ...     struct_config = StructConfig(tag_field="op", tag=str.lower)
    ...     pass

    >>> # Use the base class to pass on the configuration
    ... class Get(TaggedBase):
    ...     key: str

    >>> class Put(TaggedBase):
    ...     key: str
    ...     val: str

    >>> msg = Get("my key").struct_dump_json()

    >>> msg  # "op" is the tag field, "get" is the tag
    b'{"op":"get","key":"my key"}'

    >>> from structtype import StructAdapter

    >>> adapter = StructAdapter(Get | Put)

    >>> # The tag value is used to determine the message type
    ... adapter.struct_validate_json(b'{"op": "put", "key": "my key", "val": "my val"}')
    Put(key='my key', val='my val')

    >>> adapter.struct_validate_json(b'{"op": "get", "key": "my key"}')
    Get(key='my key')


.. _omit_defaults:

Omitting Default Values
-----------------------

By default, ``structtype`` encodes all fields in a Struct type, including optional
fields (those configured with a default value).

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class User(Struct):
    ...     name : str
    ...     email : str | None = None
    ...     groups : set[str] = set()

    >>> alice = User("alice")

    >>> alice  # email & groups are using the default values
    User(name='alice', email=None, groups=set())

    >>> alice.struct_dump_json()  # default values are present in encoded message
    b'{"name":"alice","email":null,"groups":[]}'

If the default values are known on the decoding end (making serializing them
redundant), it may be beneficial and desired to omit default values from the
encoded message. This can be done by configuring ``omit_defaults=True`` as part
of the Struct definition:

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Field

    >>> class User(Struct):
    ...     struct_config = StructConfig(omit_defaults=True)
    ...     name : str
    ...     email : str | None = None
    ...     groups : set[str] = set()

    >>> alice = User("alice")

    >>> alice.struct_dump_json()  # default values are omitted
    b'{"name":"alice"}'

    >>> bob = User("bob", email="bob@company.com")

    >>> bob.struct_dump_json()
    b'{"name":"bob","email":"bob@company.com"}'

Omitting defaults reduces the size of the encoded message, and often also
improves encoding and decoding performance (since there's less work to do).

``omit_defaults`` affects `struct_dump_json`
and `struct_dump`. It has no effect on `dict()` or manual value extraction,
which always include every field.

Note that detection of default values is optimized for performance; in certain
situations a default value may still be encoded. For the curious, the current
detection logic is as follows:

.. code-block:: python

    >>> from structtype import Factory
    >>> def matches_default(value: Any, default: Any) -> bool:
    ...     """Whether a value matches the default for a field"""
    ...     if value is default:
    ...         return True
    ...     if type(default) is Factory:
    ...         if type(value) is not default.factory:
    ...             return False
    ...         return default.factory in (list, set, dict, tuple, frozenset) and len(value) == 0
    ...     return False

This detection never calls the callable wrapped by ``Factory``. A field
configured with a ``Factory`` is only omitted when the factory is one of the
builtin collection constructors (``list``, ``dict``, ``set``, ``tuple``, or
``frozenset``). Any other callable (a user-defined function, a ``lambda``, or a
``Struct``/``dataclass``/``attrs`` type) is treated as opaque, so the field is
always encoded, even when the value it produces is empty. To omit an empty
collection default, configure the builtin constructor directly:

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Factory
    >>> class Basket(Struct):
    ...     struct_config = StructConfig(omit_defaults=True)
    ...     items: list[int] = Factory(list)

The field annotation supplies the element type, so ``Factory(list)`` still type
checks. Specifying a ``Factory`` wrapping a custom callable works too:
``structtype`` never shares mutable default values between instances.


.. _forbid-unknown-fields:

Forbidding Unknown Fields
-------------------------

By default ``structtype`` will skip unknown fields encountered when decoding into
``Struct`` types. This is normally desired, as it allows for
:doc:`schema-evolution` and more flexible decoding.

One downside is that typos may go unnoticed when decoding ``Struct`` types with
optional fields. For example:

.. code-block:: python

    >>> class Example(Struct):
    ...     field_one: int
    ...     field_two: bool = False

    >>> Example.struct_validate_json(
    ...     b'{"field_one": 1, "field_twoo": true}',  # oops, a typo
    ... )
    Example(field_one=1, field_two=False)

In this example, the misspelled ``"field_twoo"`` is ignored since no field with
that name exists. Since ``field_two`` has a default value, the default is used
and no error is raised for a missing field.

To prevent typos like this, you can configure ``forbid_unknown_fields=True`` as
part of the struct definition. If this option is enabled, any unknown fields
encountered will result in an error.

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Example(Struct):
    ...     struct_config = StructConfig(forbid_unknown_fields=True)
    ...     field_one: int
    ...     field_two: bool = False

    >>> Example.struct_validate_json(
    ...     b'{"field_one": 1, "field_twoo": true}',  # oops, a typo
    ... )
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: Object contains unknown field `field_twoo`


.. _renaming-fields:

Renaming Fields
---------------

Sometimes you want the field name used in the encoded message to differ from
the name used by your Python code. Perhaps you want a ``camelCase`` naming
convention in your JSON messages, but to use ``snake_case`` field names in
Python.

``structtype`` supports two places for configuring a field's name used for
encoding/decoding:

**On the field definition**

If you're only renaming a few fields, you might find configuring the new names
as part of the field definition to be the simplest option. To do this you can
use the ``alias`` argument in `structtype.Field`. Any fields declared with
this option will use the new name for encoding/decoding.

.. code-block:: python

    >>> from typing import Annotated
    >>> from structtype import Struct, Field

    >>> class Example(Struct):
    ...     x: int
    ...     y: int
    ...     z: Annotated[int, Field(alias="field_z")]  # renamed to "field_z"

    >>> # Python code uses the original field names
    ... ex = Example(x=1, y=2, z=3)

    >>> # Encoded messages use the renamed field names
    ... ex.struct_dump_json()
    b'{"x":1,"y":2,"field_z":3}'

    >>> # Decoding also uses the renamed field names
    ... Example.struct_validate_json(b'{"x": 1, "y": 2, "field_z": 3}')
    Example(x=1, y=2, z=3)

**On the struct definition**

If you're renaming lots of fields (especially if you're renaming them with a
naming convention like ``camelCase``), you may wish to make use of the
``rename`` configuration option in the `Struct` definition instead. This can
take a few different values:

- ``None``: the default, no field renaming (``example_field``)
- ``"lower"``: lowercase all fields (``example_field``)
- ``"upper"``: uppercase all fields (``EXAMPLE_FIELD``)
- ``"camel"``: camelCase all fields (``exampleField``)
- ``"pascal"``: PascalCase all fields (``ExampleField``)
- ``"kebab"``: kebab-case all fields (``example-field``)
- A mapping from field names to the renamed names. Field names missing from the
  mapping will not be renamed.
- A callable (signature ``rename(name: str) -> str | None``) to use to
  rename all field names. Note that ``None`` for a return value indicates the
  original field name should be used.

The renamed field names are used for encoding and decoding only, any python
code will still refer to them using their original names.

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Field

    >>> class Example(Struct):
    ...     struct_config = StructConfig(rename="camel")
    ...     """A struct with fields renamed using camelCase"""
    ...     field_one: int
    ...     field_two: str

    >>> # Python code uses the original field names
    ... ex = Example(1, field_two="two")

    >>> # Encoded messages use the renamed field names
    ... ex.struct_dump_json()
    b'{"fieldOne":1,"fieldTwo":"two"}'

    >>> # Decoding uses the renamed field names
    ... Example.struct_validate_json(b'{"fieldOne": 3, "fieldTwo": "four"}')
    Example(field_one=3, field_two='four')

    >>> # Decoding errors also use the renamed field names
    ... Example.struct_validate_json(b'{"fieldOne": 5}')
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: Object missing required field `fieldTwo`

If renaming to camelCase, you may run into issues if your field names contain
acronyms (e.g. ``FQDN`` in ``setHostnameAsFQDN``). Some JSON style guides
prefer to fully-uppercase these components (``FQDN``), but ``structtype`` has no
way to know if a component is an acronym or not (and so will result in
``Fqdn``). As such, we recommend using an explicit dict mapping for renaming if
generating `Struct` types to match an existing API.

.. code-block:: python

    # https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/pod-v1/#PodSpec
    # An explicit mapping from python name -> JSON field name
    v1podspec_names = {
        ...
        "service_account_name": "serviceAccountName",
        "set_hostname_as_fqdn": "setHostnameAsFQDN",
        ...
    }

    # Pass the mapping to `rename` to explicitly rename all fields
    class V1PodSpec(Struct):
        struct_config = StructConfig(rename=v1podspec_names)
        ...
        service_account_name: str = ""
        set_hostname_as_fqdn: bool = False
        ...


Note that if both the ``rename`` configuration option and the ``alias`` arg to
`structtype.Field` are used, names set explicitly via `structtype.Field` take
precedence.

.. code-block:: python

    >>> from typing import Annotated
    >>> from structtype import Struct, StructConfig, Field

    >>> class Example(Struct):
    ...     struct_config = StructConfig(rename="camel")
    ...     field_x: int
    ...     field_y: Annotated[int, Field(alias="y")]  # set explicitly

    >>> Example(1, 2).struct_dump_json()
    b'{"fieldX":1,"y":2}'


.. _struct-array-like:

Encoding/Decoding as Arrays
---------------------------

By default, Structs encode as JSON objects, with both keys and values present.

.. code-block:: python

    >>> from structtype import Struct, Field

    >>> class Point(Struct):
    ...     x: int
    ...     y: int

    >>> Point(1, 2).struct_dump_json()
    b'{"x":1,"y":2}'

If you need higher performance (at the cost of more inscrutable message
encoding), you can set ``array_like=True`` on a struct definition. Structs with
this option enabled are encoded/decoded as array-like types, removing the field
names from the encoded message. This can provide on average another ~2x speedup
for decoding (and ~1.5x speedup for encoding).

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class Point2(Struct):
    ...     struct_config = StructConfig(array_like=True)
    ...     x: int
    ...     y: int

    >>> Point2(1, 2).struct_dump_json()
    b'[1,2]'

    >>> Point2.struct_validate_json(b'[3,4]')
    Point2(x=3, y=4)

Note that :ref:`struct-tagged-unions` also work with structs with
``array_like=True``. In this case the tag is encoded as the first item in the
array, and is used to determine which type in the union to use when decoding.

.. code-block:: python

    >>> from structtype import Struct, StructConfig, Field

    >>> from typing import Union

    >>> class Get(Struct):
    ...     struct_config = StructConfig(tag=True, array_like=True)
    ...     key: str

    >>> class Put(Struct):
    ...     struct_config = StructConfig(tag=True, array_like=True)
    ...     key: str
    ...     val: str

    >>> Get("my key").struct_dump_json()
    b'["Get","my key"]'

    >>> from structtype import StructAdapter

    >>> StructAdapter(Get | Put).struct_validate_json(
    ...     b'["Put", "my key", "my val"]',
    ... )
    Put(key='my key', val='my val')




Serialization Protocols
-----------------------

``structtype`` provides JSON as its primary serialization protocol. All JSON
operations are available as methods on ``Struct`` instances, or via
``StructAdapter`` for encoding non-struct objects. A row-iterating CSV codec is
also available; see :ref:`csv` below.

Encoding
--------

Struct instances are encoded to JSON using ``struct_dump_json()``:

.. code-block:: python

    >>> from structtype import Struct

    >>> class User(Struct):
    ...     name: str
    ...     groups: set[str] = set()
    ...     email: str | None = None

    >>> alice = User("alice")
    >>> alice.struct_dump_json()
    b'{"name":"alice","groups":[],"email":null}'

Both ``struct_dump_json`` and ``struct_dump`` accept a ``sort_keys`` parameter
(default ``False``). When True, object keys are sorted like
``json.dumps(..., sort_keys=True)``: the **original Python keys** are compared,
so numeric keys sort numerically (``2`` before ``10``), strings sort
lexicographically, and datetimes sort chronologically. ``struct_dump_json``
stringifies supported non-``str`` keys (the same key types the unsorted encoder
accepts) only for output. Keys of incomparable types raise ``TypeError``, as in
``json.dumps``. If two keys still render to the same name (for example two
distinct ``nan`` keys), ``struct_dump_json`` raises ``SerializationError``
because JSON object names should be unique. The unsorted encoder still emits
such duplicate names, as before.

For encoding non-struct objects, ``StructAdapter`` can be used:

.. code-block:: python

    >>> from structtype import StructAdapter

    >>> StructAdapter(dict).struct_dump_json({"hello": "world"})
    b'{"hello":"world"}'

Decoding
--------

JSON is decoded into a struct instance using ``struct_validate_json()``:

.. code-block:: python

    >>> User.struct_validate_json(b'{"name":"alice","groups":[],"email":null}')
    User(name='alice', groups=set(), email=None)


.. _typed-decoding:

Typed Decoding
--------------

``structtype`` validates data during decoding against the struct's type
annotations. If a message doesn't match the expected type, an error is raised
with a clear message:

.. code-block:: python

    >>> User.struct_validate_json(
    ...     b'{"name": "bill", "groups": ["devops", 123]}'
    ... )
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: Expected `str`, got `int` - at `$.groups[1]`

.. _strict-vs-lax:

"Strict" vs "Lax" Mode
~~~~~~~~~~~~~~~~~~~~~~

``structtype`` won't perform unsafe implicit conversion by default ("strict"
mode). For example, if an integer is specified and a string is provided instead,
an error is raised rather than casting:

.. code-block:: python

    >>> User.struct_validate_json(
    ...     b'{"name":"alice","groups":[1,2,3]}'
    ... )
    Traceback (most recent call last):
      File "<stdin>", line 1, in <module>
    structtype.ValidationError: Expected `str`, got `int` - at `$.groups[0]`

For cases where you'd like a more lax set of conversion rules, pass
``strict=False``:

.. code-block:: python

    >>> User.struct_validate_json(
    ...     b'{"name":"alice","groups":["admin"],"email":null}',
    ...     strict=False
    ... )
    User(name='alice', groups={'admin'}, email=None)

The following table summarizes lax-mode behavior per type.  "Source" means the
input type that gets automatically converted.

.. list-table::
   :header-rows: 1
   :widths: 25 35 40

   * - Target type
     - Lax conversions allowed
     - Example
   * - ``None``
     - ``str`` → ``None`` (case-insensitive ``"null"``)
     - ``"null"`` → ``None``
   * - ``bool``
     - ``str`` → ``bool`` (``"true"``/``"false"``, case-insensitive); ``int`` 0/1 → ``bool``
     - ``"TRUE"`` → ``True``; ``1`` → ``True``
   * - ``int``
     - ``str`` → ``int``; ``float`` → ``int`` (exact integers only)
     - ``"123"`` → ``123``; ``1.0`` → ``1``
   * - ``float``
     - ``str`` → ``float``
     - ``"3.14"`` → ``3.14``
   * - ``datetime.datetime``
     - ``int``/``float``/``str`` → datetime (epoch seconds, UTC)
     - ``1617405490`` → datetime
   * - ``datetime.timedelta``
     - ``int``/``float``/``str`` → timedelta (total seconds)
     - ``90.5`` → timedelta(seconds=90, microseconds=500000)

**Types with no lax mode:** ``str``, ``bytes``, ``bytearray``, ``memoryview``,
``datetime.time``, ``datetime.date``, ``uuid.UUID``, ``decimal.Decimal``,
``pathlib.PurePath`` / ``pathlib.Path``, ``ipaddress.IPv4Address``,
``ipaddress.IPv6Address``, ``ipaddress.IPv4Network``,
``ipaddress.IPv6Network``, ``ipaddress.IPv4Interface``,
``ipaddress.IPv6Interface``,
``enum.Enum``, ``set``, ``frozenset``, ``list``, ``tuple``, ``dict``,
``Struct``, ``dataclass``, ``NamedTuple``.  These types never perform implicit
string-to-type conversion regardless of the ``strict`` setting.

.. important::

   ``struct_validate_json`` and ``struct_validate`` handle ``strict=False``
   differently:

   - **struct_validate_json**: no side effects — JSON keys are inherently
     strings and the decoder handles key parsing natively.
   - **struct_validate**: automatically enables string-to-type conversion
     for dict keys as well as values (e.g. a dict with string keys
     ``{"1": "foo"}`` validates against ``Dict[int, str]``).  This is
     because lax mode is designed for string-heavy untyped protocols (URL
     query strings, form data, CSV) where everything arrives as strings.

See :doc:`supported-types` for per-type details.

.. _csv:

CSV
---

``Struct`` can also encode and decode CSV with ``struct_validate_csv()`` and
``struct_dump_csv()``. These methods work with the standard library's
:mod:`csv` module: ``struct_validate_csv(row)`` decodes one row (a sequence of
cell strings) into a ``Struct``, and ``struct_dump_csv()`` returns one row as a
list of cell strings to pass to ``csv.writer.writerow()``. structtype does no
buffer, bytes, or encoding handling — the caller owns the delimiter, quoting,
dialect, encoding, and stream.

CSV is positional: cell ``j`` is matched to field ``j`` in ``__struct_fields__``
declaration order. There is no header row, and ``alias`` / ``rename`` do not
apply.

.. code-block:: python

    import csv
    import io
    from structtype import Struct

    class User(Struct):
        user_id: int
        name: str
        active: bool | None = None

    text = "1,alice,true\n2,bob,\n"

    # Decode: one validated Struct per reader row.
    for row in csv.reader(io.StringIO(text, newline="")):
        print(User.struct_validate_csv(row))

    records = [
        User.struct_validate_csv(row)
        for row in csv.reader(io.StringIO(text, newline=""))
    ]

    # Encode: one row per Struct.
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(records[0].struct_dump_csv())
    assert out.getvalue() == "1,alice,true\n"

``struct_validate_csv()`` decodes one row and returns a ``Struct``;
``struct_dump_csv()`` returns one row as a list of cell strings.

CSV cells are always strings, so decoding is always **lax** (equivalent to
``strict=False``): ``"1"`` coerces to ``1``, ``"true"`` to ``True``, and so on.
There is no ``strict`` parameter. A cell whose text is in ``null_values`` (by
default just the empty string) decodes to ``None``; ``Optional`` fields accept
it, while required fields raise a ``ValidationError``. Extra cells beyond the
field count are ignored by default; set ``forbid_unknown_fields=True`` to raise
a ``ValidationError`` instead. Missing trailing cells use field defaults (or
raise if required).

Only **flat scalar** fields are supported. Nested ``Struct`` values and
``list`` / ``tuple`` / ``dict`` / ``set`` cells are rejected: a
``ValidationError`` on decode, and a ``SerializationError`` on dump. On dump,
``None`` becomes an empty cell, ``True`` / ``False`` become ``true`` /
``false``,
``bytes`` become base64 strings, ``Enum`` members use their value, and the
``datetime`` family, ``uuid.UUID``, ``decimal.Decimal``, ``pathlib.Path``, and
the ``ipaddress`` family use their standard string forms.

``struct_dump_csv()`` always returns every field, in declaration order, as one
positional column, so ``omit_defaults`` does not apply to CSV. For
``array_like=True`` structs a configured ``tag`` is written as the first cell
and validated on decode, matching the JSON codec; other structs ignore
``tag``.

``Validator`` and ``Serializer`` codecs and ``Constraint`` validators
attached to flat scalar fields are honored. Decoding runs ``Validator`` and
enforces constraints; dumping runs ``Serializer``. As with the JSON codecs,
constraints are validation-time only and are not re-checked on dump.

``null_values`` is the only structtype option; everything else belongs to the
caller's reader/writer. Change the delimiter or quoting by configuring the
``csv`` object, and decode bytes yourself before wrapping them in a
``StringIO`` (or open the file in text mode with the desired encoding):

.. code-block:: python

    text = "1;alice;true\n2;bob;\n"
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";")
    users = [
        User.struct_validate_csv(row, null_values=("", "NA")) for row in reader
    ]

    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(users[0].struct_dump_csv())

.. _to-builtins-vs-asdict:

Converting to and from Builtin Types
------------------------------------

In some cases, ``structtype`` only needs to process part of a message, and the
rest is handled by another library. For these situations, ``struct_dump`` and
``struct_validate`` convert between high-level types and plain builtin types
(`dict`, `list`, `str`, `int`, ...) without going through an encoded
representation.

- ``struct_dump`` is the "encoding" half. It applies the same semantics as
  ``struct_dump_json`` — just with builtin Python types as the output rather
  than JSON bytes. This includes:

  - Struct-level settings: ``rename``, :ref:`omit_defaults`, ``array_like``,
    and ``tag`` for :ref:`tagged unions <struct-tagged-unions>`.
  - Omission of :ref:`UNSET <unset-type>` fields.
  - Recursive expansion of nested `structtype.Struct`, `dataclasses.dataclass`,
    attrs_, `typing.TypedDict`, and `typing.NamedTuple` values.
  - Value-level conversions of types that don't map directly to builtin
    types: `bytes` / `bytearray` / `memoryview` to base64 string,
    `datetime.datetime` / `datetime.date` / `datetime.time` /
    `datetime.timedelta` to ISO 8601 string, `uuid.UUID`,
    `decimal.Decimal`, `pathlib.Path`, and the `ipaddress` family to
    string, `set` / `frozenset` to `list`, ``frozendict`` to `dict`,
    `enum.Enum` to its member value.

- ``struct_validate`` is the "decoding" half: it takes builtin types and
  validates them against a schema, producing high-level types.

.. code-block:: python

    >>> from structtype import Struct, StructConfig

    >>> class User(Struct):
    ...     struct_config = StructConfig(omit_defaults=True)
    ...     name: str
    ...     groups: set[str] = set()
    ...     email: str | None = None

    >>> alice = User("alice")

    >>> # struct_dump applies omit_defaults and expands nested types
    ... alice.struct_dump()
    {'name': 'alice'}

    >>> # struct_validate is the inverse operation
    ... User.struct_validate({"name": "bill", "groups": ["devops"]})
    User(name='bill', groups={'devops'}, email=None)

The :ref:`Converters <structs-converters>` section below covers how to combine
``struct_dump`` / ``struct_validate`` with other serialization libraries, and
the :class:`StructAdapter` helper.

Note that ``dict(struct_instance)`` is *not* equivalent to ``struct_dump``. It
performs a one-to-one conversion of a single struct instance to a `dict` using
the raw attribute names.

None of the semantics listed above apply. Every field is included regardless
of ``omit_defaults`` or `structtype.UNSET`, ``rename`` and ``tag`` are ignored,
nested `structtype.Struct` / `dataclasses.dataclass` / attrs_ values are left
as-is, and the value-level type conversions listed above are not applied.

Prefer ``struct_dump`` when the output is intended for serialization.


.. _structs-converters:

Converters
----------

.. currentmodule:: structtype

``structtype.Struct`` provides builtin support for ``Python`` and ``Json``
validating and dumping.
Support for additional protocols may be
added by combining a serialization library with structtype's *converter
functions*: `struct_dump` and `struct_validate`.

- `struct_dump`: takes an object composed of any :doc:`supported type
  <supported-types>` and converts it into one composed of only simple builtin
  types typically supported by Python serialization libraries.

- `struct_validate`: takes an object composed of any :doc:`supported type
  <supported-types>`, and converts it to match a specified schema (validating
  along the way). If the conversion fails due to a schema mismatch, a nice
  error message is raised.

These functions are designed to be paired with a Python serialization library as
pre/post processors for typical ``dumps`` and ``loads`` functions.

For example, if ``structtype`` didn't already provide support for ``json``, you
could add support by wrapping the standard library's `json` module as follows:

.. code-block:: ipython

    In [1]: import json
       ...: from typing import Any
       ...:
       ...: from structtype import Struct

    In [2]: def encode(obj):
       ...:     return json.dumps(obj.struct_dump())

    In [3]: def decode(msg, cls):
       ...:     return cls.struct_validate(json.loads(msg))

    In [4]: class Point(Struct):
       ...:     x: int
       ...:     y: int

    In [5]: x = Point(1, 2)

    In [6]: msg = encode(x)  # Encoding a high-level type works

    In [7]: msg
    '{"x": 1, "y": 2}'

    In [8]: decode(msg, Point)  # Decoding a high-level type works
    Point(x=1, y=2)

    In [9]: decode('{"x": "oops", "y": 2}', Point)  # Schema mismatches error
    ---------------------------------------------------------------------------
    ValidationError                           Traceback (most recent call last)
    Cell In[9], line 1
    ----> 1 decode('{"x": "oops", "y": 2}', Point)  # Schema mismatches error

    Cell In[3], line 2, in decode(msg, cls)
         1 def decode(msg, cls):
    ---> 2     return cls.struct_validate(json.loads(msg))

    ValidationError: Expected `int`, got `str` - at `$.x`


Since all serialization targets differ, `struct_dump` and `struct_validate` have
several configuration options:

- ``builtin_types``: an iterable of additional types to treat as builtin types,
  beyond the standard `dict`, `list`, `tuple`, `set`, `frozenset`, `str`,
  `int`, `float`, `bool`, and `None`. See the `decimal.Decimal` example in
  :doc:`supported-types` and the :ref:`DynamoDB example <dynamodb-example>`.

- ``str_keys``: whether the wrapped protocol only supports strings for object
  keys, rather than any hashable type.

- ``strict``: `struct_validate` only. Whether type coercion rules should be strict.
  Defaults is True, setting to False enables a wider set of coercion rules from
  string to non-string types for all values. Among other uses, this may be used
  to handle completely untyped protocols like URL querystrings, where only
  string values exist. See :ref:`strict-vs-lax` for more information.

- ``from_attributes``: `struct_validate` only. If True, input objects may be coerced
  to ``Struct`` / ``dataclass`` / ``attrs`` types by extracting attributes from the
  input matching fields in the output type. One use case is converting database
  query results (ORM or otherwise) to structtype structured types. The default is
  False. When the input is a non-dict object, matching accepts both the Python
  field name and the alias; dict/JSON input matches by alias only.

- ``sort_keys``: `struct_dump` and `struct_dump_json`. If True, the original
  Python keys are sorted, like `json.dumps(sort_keys=True)`: numeric keys
  numerically, strings lexicographically. `struct_dump_json` stringifies
  supported non-`str` keys for output; incomparable key types raise
  `TypeError`, and colliding rendered names raise `SerializationError`. The
  default is False.

Custom types — types other than those :doc:`natively supported
<supported-types>` — are handled by implementing the ``struct_dump`` /
``struct_validate`` protocol methods on the type, or by attaching a
``Validator(...), Serializer(...)`` to the field annotation. See
:doc:`extending`.

Mapping Protocol
----------------

``Struct`` instances support the mapping protocol. ``dict(p)`` returns a shallow
`dict` mapping Python field names to values, while ``list(p)`` and ``iter(p)``
yield ``(name, value)`` pairs in declaration order:

.. code-block:: python

    >>> from structtype import Struct

    >>> class User(Struct):
    ...     name: str
    ...     groups: set[str] = set()

    >>> alice = User("alice", groups={"admin"})

    >>> dict(alice)
    {'name': 'alice', 'groups': {'admin'}}

    >>> list(alice)
    [('name', 'alice'), ('groups', {'admin'})]

    >>> [name for name, _ in alice]
    ['name', 'groups']

Note that ``dict(p)`` is *not* equivalent to ``struct_dump``; see
:ref:`to-builtins-vs-asdict` for the differences.

StructAdapter
~~~~~~~~~~~~~

For encoding and validating plain types without defining a full ``Struct``
subclass, use :class:`StructAdapter`. It wraps any supported type and
provides `struct_dump_json`, `struct_validate_json`,
`struct_dump`, and `struct_validate` methods:

**Generic JSON** — construct with ``Any`` for a type-agnostic codec:

.. code-block:: python

    >>> import typing
    >>> from structtype import StructAdapter

    >>> codec = StructAdapter(typing.Any)
    >>> codec.struct_dump_json({"users": [{"id": 1}, {"id": 2}]})
    b'{"users":[{"id":1},{"id":2}]}'
    >>> codec.struct_validate_json(b'[1, "hello", true, null]')
    [1, 'hello', True, None]

**Typed** — pass a specific type for validated decoding:

.. code-block:: python

    >>> adapter = StructAdapter(list[int])
    >>> adapter.struct_validate_json(b"[1, 2, 3]")
    [1, 2, 3]

    >>> adapter.struct_validate_json(b'[1, 2, "oops"]')
    Traceback (most recent call last):
        ...
    structtype.ValidationError: Expected `int`, got `str` - at `$[2]`

    >>> StructAdapter(dict[str, int]).struct_dump_json({"a": 1})
    b'{"a":1}'

This is used throughout the :doc:`supported-types <supported-types>`
documentation to demonstrate structtype's type handling without
creating named ``Struct`` subclasses for every example.

``Constraint`` annotations are supported on concrete types. A ``Constraint``
attached to a union or optional type is rejected at construction, matching
``Struct`` class creation; use ``Annotated[T, Constraint(...)] | None`` for
optional fields. ``Validator`` and ``Serializer`` annotations are not
supported on ``StructAdapter`` (implement the ``struct_dump`` /
``struct_validate`` protocol instead).


String-constructible custom types
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

For a *custom* type that is constructed from a single string argument
(``Fraction``, ``HttpUrl``, ...), attach a :class:`Validator` and
:class:`Serializer`:

.. code-block:: python

    >>> from structtype import Struct, Serializer, Validator
    >>> from typing import Annotated
    >>> from fractions import Fraction

    >>> class Config(Struct):
    ...     ratio: Annotated[Fraction, Validator(Fraction), Serializer(str)]

    >>> Config.struct_validate_json(b'{"ratio": "1/3"}')
    Config(ratio=Fraction(1, 3))

The field stores the ``Fraction`` object: ``Serializer(str)`` encodes it as a
string and ``Validator(Fraction)`` parses it back. See :doc:`extending` for
details on per-field Validators and Serializers.


.. _type annotations: https://docs.python.org/3/library/typing.html
.. _pydantic: https://pydantic.dev/docs/validation/latest/get-started/
.. _mypy: https://mypy.readthedocs.io/en/stable/
.. _pyright: https://github.com/microsoft/pyright
.. _attrs: https://www.attrs.org/en/stable/index.html
.. _pattern matching: https://docs.python.org/3/reference/compound_stmts.html#the-match-statement
.. _PEP 636: https://peps.python.org/pep-0636/
.. _PEP 563: https://peps.python.org/pep-0563/
.. _dataclasses: https://docs.python.org/3/library/dataclasses.html
.. _tagged unions: https://en.wikipedia.org/wiki/Tagged_union
.. _rich: https://rich.readthedocs.io/en/stable/pretty.html
.. _keyword-only parameters: https://docs.python.org/3/glossary.html#term-parameter
.. _lambda: https://docs.python.org/3/tutorial/controlflow.html#lambda-expressions
