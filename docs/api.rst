API Docs
========

Structs
-------

.. currentmodule:: structtype

.. autoclass:: Struct
    :members: struct_dump_json, struct_validate_json, struct_dump, struct_validate,
              struct_validate_csv, struct_dump_csv, struct_check_types

    .. attribute:: __struct_fields__

        :type: tuple[str, ...]

        A tuple of the field names in declaration order. Available on both the
        struct type and on instances.

    .. attribute:: __struct_alias_fields__

        :type: tuple[str, ...]

        A tuple of the field names used for serialization, in declaration
        order. These are the field names after applying any ``rename``
        configuration. Available on both the struct type and on instances.

    .. attribute:: __struct_defaults__

        :type: tuple[Any, ...]

        A tuple of the default values for each field, in declaration order.
        Fields without a default use ``NODEFAULT``. Available on both the
        struct type and on instances.

    .. attribute:: __struct_config__

        :type: StructConfig

        The :class:`StructConfig` for this struct type. Available on both the
        struct type and on instances.

    .. attribute:: struct_config

        :type: StructConfig

        The ``StructConfig`` dict as declared in the class body (sparse —
        only the keys the user explicitly set). Always present: defaults to
        ``{}`` when no class in the hierarchy declares one. When a subclass
        declares none, it exposes the same dictionary object as the nearest
        declaring base; treat it as read-only. Mutating it does not recompile
        the struct. Available on both the struct type and on instances. Use
        ``__struct_config__`` for the fully-resolved configuration.

    .. attribute:: __match_args__

        :type: tuple[str, ...]

        A tuple of the field names used for positional pattern matching.
        Available on the struct type.

    .. attribute:: __signature__

        :type: inspect.Signature

        The computed ``__init__`` signature for the struct type. Available on
        the struct type.

    .. attribute:: __slots__

        :type: tuple[str, ...]

        The field names stored as instance slots. On the base ``Struct`` class
        this is empty; subclasses get one slot per field.

    .. method:: __iter__()

        Iterate over the struct as ``(name, value)`` pairs in declaration
        order. This enables ``dict(p)``, ``list(p)``, and ``iter(p)`` support.

    .. method:: __copy__()

        Return a shallow copy of the struct, enabling ``copy.copy(p)``.

    .. method:: __replace__(**changes)

        Create a new struct with the given fields replaced, enabling
        ``copy.replace(p, ...)``.

    .. method:: __reduce__()

        Return state information for pickling, enabling ``pickle.dump`` and
        ``copy.deepcopy`` support.

    .. method:: __rich_repr__()

        Return a list of ``(name, value)`` pairs used by IPython and Jupyter
        for a structured display of the struct.

    .. note::

        A field name may shadow any of these methods or attributes (for
        example a field called ``struct_dump``). Shadowing is allowed, but
        the field's slot then takes precedence, so the member is no longer
        reachable on instances. Struct creation emits a ``UserWarning``
        when a new field's name starts with ``struct_`` and matches a
        known struct member (the ``struct_*`` methods above or
        ``struct_config``). A ``struct_``-prefixed name that matches no
        known member, and shadowing of anything else (parent methods,
        dunders), is silent — as in plain Python. Re-declaring a parent's
        *field* is normal overriding and stays silent too. Use
        ``warnings.filterwarnings("error", ...)`` to turn the warning into
        a hard error.

.. autoclass:: StructMeta(name, bases, namespace, /)

.. note::

   Generic ``Struct`` definitions follow the dataclass model: ``Box[int]`` is
   a :mod:`typing` alias, not a specialized class. Type parameters are
   resolved by :func:`structtype.fields`, :func:`structtype.json_schema`, and
   :class:`structtype.StructAdapter`; construction and the ``struct_*`` methods
   operate on the origin class and do not enforce them. Use
   ``StructAdapter(Box[int])`` when runtime enforcement is required.

.. autofunction:: structtype.fields

.. autofunction:: structtype.json_schema

.. autofunction:: structtype.json_schema_dump

.. autofunction:: structtype.json_schema_components

.. autoclass:: structtype.FieldInfo
    :members: required

    .. note::

       ``FieldInfo`` is the *read* side of field metadata — you obtain it by
       calling :func:`structtype.fields`. To *set* metadata (aliases,
       descriptions, JSON schema extra, …) on a field, use
       :class:`typing.Annotated` with :class:`Field` in the annotation —
       see :doc:`annotation`.

    .. attribute:: name

        The Python field name (the name used in ``__init__`` and as a dict
        key).

    .. attribute:: alias

        The name used for serialization — equals *name* unless
        ``Field(alias=...)`` or ``StructConfig(rename=...)`` is used.

    .. attribute:: type

        The field's type annotation.

    .. attribute:: default

        The default value, or ``NODEFAULT`` for required fields.

    .. attribute:: default_factory

        A callable that produces the default value, or ``NODEFAULT`` if
        none.

    **Example:**

    .. code-block:: python

        >>> from structtype import Struct, fields, Factory
        >>> class User(Struct):
        ...     name: str
        ...     age: int = 0
        >>> for info in fields(User):
        ...     print(f"{info.name}: required={info.required}")
        name: required=True
        age: required=False

.. autoclass:: structtype.StructConfig

    A :class:`typing.TypedDict` with ``total=False`` containing the supported
    optional keys. ``StructConfig(frozen=True)`` returns a plain ``dict`` at
    runtime.

    .. important::

        ``isinstance(x, StructConfig)`` raises ``TypeError`` on all Python
        versions. Use ``isinstance(x, dict)`` instead, or access individual
        keys directly.

    Keys:

    .. attribute:: frozen

        :type: bool

        Make instances immutable — ``setattr``/``delattr`` raise
        ``AttributeError`` (``immutable type: 'X'``). Enables ``__hash__``
        (only when ``eq=True``, the default). See :ref:`struct-frozen`.

    .. attribute:: eq

        :type: bool

        Generate ``__eq__`` and ``__ne__``. Enabled by default.

    .. attribute:: order

        :type: bool

        Generate ``__lt__``, ``__le__``, ``__gt__``, ``__ge__``.
        Requires ``eq=True``. See :ref:`struct-equality-and-order`.

    .. attribute:: kw_only

        :type: bool

        All fields are keyword-only in ``__init__`` when enabled. Disabled by
        default.

    .. attribute:: repr_omit_defaults

        :type: bool

        Omit fields identical to (``is``) their default value, plus empty
        builtin ``Factory`` collections, in ``__repr__``. Described in
        :doc:`advanced_configuration`.

    .. attribute:: array_like

        :type: bool

        Encode as positional array (``list``/``tuple``) instead of a
        JSON object. Described in :doc:`supported-types`.

    .. attribute:: weakref

        :type: bool

        Allow ``weakref.ref`` on instances (one pointer per instance).
        Described in :doc:`advanced_configuration`.

    .. attribute:: dict

        :type: bool

        Give instances a ``__dict__`` for arbitrary runtime attributes.
        Described in :doc:`advanced_configuration`.

    .. attribute:: cache_hash

        :type: bool

        Cache the hash of frozen struct instances after the first
        ``hash()`` call. Described in :doc:`advanced_configuration`.

    .. attribute:: omit_defaults

        :type: bool

        Omit fields identical to (``is``) their default value, plus empty
        builtin ``Factory`` collections, in ``struct_dump_json`` output. See
        :ref:`omit_defaults`.

    .. attribute:: forbid_unknown_fields

        :type: bool

        Raise ``ValidationError`` on unknown keys in
        ``struct_validate``/``struct_validate_json``, on extra elements in
        array-like input, and on extra cells in ``struct_validate_csv`` rows.
        See :ref:`forbid-unknown-fields`.

    .. attribute:: check_types_on_init

        :type: bool

        Run type and constraint validation on every ``__init__`` call.
        See :ref:`struct-check-types-on-init`.

    .. attribute:: tag

        :type: bool | str | int | Callable[[str], str | int] | None

        The discriminant value used for tagged unions — either a fixed
        value or a callable that maps the class qualname (for example
        ``Outer.Inner``) to one. Set to ``False`` to explicitly disable
        tagging. See :ref:`struct-tagged-unions`.

    .. attribute:: tag_field

        :type: str | None

        The key used to store the discriminant value. Defaults to
        ``"type"`` when either *tag* or *tag_field* is set. See
        :ref:`struct-tagged-unions`.

    .. attribute:: rename

        :type: None | Literal["lower", "upper", "camel", "pascal", "kebab"] | Callable[[str], str | None] | Mapping[str, str]

        Rename fields for serialization. Accepts a preset string
        (``"lower"``, ``"upper"``, ``"camel"``, ``"pascal"``,
        ``"kebab"``), a callable ``(name) -> new_name | None``, or a
        dict mapping original names to serialized names.
        See :ref:`renaming-fields`.

.. autodata:: NODEFAULT
   :no-value:

.. data:: ALL_BUILTIN_TYPES

   :type: tuple[type, ...]

   A tuple of all builtin types. Can be used for ``struct_dump`` argument ``builtin_types``
   to pass through all builtin types unchanged. ::

       >>> from structtype import ALL_BUILTIN_TYPES
       >>> obj.struct_dump(builtin_types=ALL_BUILTIN_TYPES)

Field
-----

.. autoclass:: Field
    :members:


Factory
-------

.. autoclass:: Factory
    :members:


Validator
---------

.. autoclass:: Validator
    :members:

    The callable converts a value composed of :doc:`natively supported
    <supported-types>` types into the annotated type. It is called during
    decoding (``struct_validate`` / ``struct_validate_json``). In
    ``struct_validate``, an existing instance of the target type bypasses the
    validator; other Python values are passed to it. JSON input is always
    passed to the validator because it starts as a decoded representation. In
    ``struct_check_types`` / ``check_types_on_init`` the validator is **not**
    called; a ``ValidationError`` is raised if the value is not already an
    instance of the target type.

    Validators are not valid on blocked types (``Any``, ``bool``, ``int``,
    ``float``, ``str``, ``list``, ``dict``, ``tuple``, ``TypedDict``,
    ``NamedTuple``, ``frozendict``, ``Literal``) and must be attached to a
    concrete type; see
    :ref:`the placement rule <annotated-placement-rule>`.

    A ``Validator`` runs before any :class:`Constraint` on the same field.


Serializer
----------

.. autoclass:: Serializer
    :members:

    The callable converts an annotated value into a value composed of
    :doc:`natively supported <supported-types>` types. It is called during
    encoding. Serializers are not valid on blocked types (``bool``, ``int``,
    ``float``, ``str``, ``list``, ``dict``, ``tuple``, ``TypedDict``,
    ``NamedTuple``, ``frozendict``, ``Any``, ``Literal``) and must be attached
    to a concrete type; see
    :ref:`the placement rule <annotated-placement-rule>`. All other types
    (``bytes``, ``datetime``, ``UUID``, ``Decimal``, ``Enum``, ``Struct``
    subclasses, etc.) are accepted.


Constraint
----------

.. autoclass:: Constraint
    :members:

    Like :class:`Validator` and :class:`Serializer`, a `Constraint` must be
    attached to a concrete type inside `Annotated`; see
    :ref:`the placement rule <annotated-placement-rule>`.


NumericConstraint
-----------------

.. autoclass:: NumericConstraint
    :members:


StrConstraint
-------------

.. autoclass:: StrConstraint
    :members:


BytesConstraint
---------------

.. autoclass:: BytesConstraint
    :members:


CollectionConstraint
--------------------

.. autoclass:: CollectionConstraint
    :members:


TimezoneConstraint
------------------

.. autoclass:: TimezoneConstraint
    :members:


Unset
-----

.. autodata:: UNSET
   :no-value:

.. autoclass:: UnsetType


StructAdapter
-------------

.. currentmodule:: structtype

.. autoclass:: StructAdapter
    :members:


Exceptions
----------

.. currentmodule:: structtype


.. autoexception:: SerializationError
    :show-inheritance:

.. autoexception:: ValidationError
    :show-inheritance:

Both exceptions subclass :class:`ValueError`.

- :class:`ValidationError` covers decoding and validation failures: malformed
  or truncated JSON, type mismatches, missing or unknown fields, constraint
  failures, and failing ``Validator`` or ``__post_init__`` hooks.
- :class:`SerializationError` covers serializer-level encoding failures:
  unsupported output types, failing ``Serializer`` callbacks, oversized byte
  strings, and containers mutated during encoding.

Unsupported dump types raise :class:`SerializationError`; unrelated API misuse
(wrong keyword arguments or invalid configuration) still raises
:class:`TypeError`, and exceptions raised by user protocol methods
(``struct_dump`` / ``model_dump``) propagate unchanged.

``Validator``, ``Serializer``, and ``Constraint`` are subclassable. An
overridden ``__call__`` is honored during decoding/encoding, matching
``Constraint`` dispatch.


Version
-------

.. autodata:: __version__
   :no-value:

   The current ``structtype`` version string.
