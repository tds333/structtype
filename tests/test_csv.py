import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Interface
from pathlib import Path
from typing import Annotated
from uuid import UUID

import pytest

import structtype as st


class Row(st.Struct):
    id: int
    name: str
    score: float | None = None


def test_validate_csv_fills_defaults():
    assert Row.struct_validate_csv(["1", "alice", "1.5"], null_values=("",)) == Row(
        1, "alice", 1.5
    )
    assert Row.struct_validate_csv(["2", "bob", ""], null_values=("",)) == Row(
        2, "bob", None
    )


def test_validate_csv_missing_required_errors():
    with pytest.raises(st.ValidationError):
        Row.struct_validate_csv(["1"], null_values=())


def test_dump_csv_cells_in_declaration_order():
    from enum import Enum

    class Level(Enum):
        HIGH = "high"

    class T(st.Struct):
        n: int
        lvl: Level
        b: bytes
        s: str | None

    assert T(1, Level.HIGH, b"\x00\x01", None).struct_dump_csv() == [
        "1",
        "high",
        "AAE=",
        "",
    ]


def test_dump_csv_rejects_container_enum_value():
    from enum import Enum

    class E(Enum):
        X = [1, 2]

    class T(st.Struct):
        v: E

    with pytest.raises(st.SerializationError, match="flat scalar"):
        T(E.X).struct_dump_csv()


def _reader(text, **fmt):
    import csv

    return csv.reader(io.StringIO(text, newline=""), **fmt)


def _writer(stream):
    import csv

    return csv.writer(stream, lineterminator="\n")


def _one(cls, buf, **fmt):
    return cls.struct_validate_csv(next(_reader(buf, **fmt)))


class User(st.Struct):
    user_id: int
    name: str
    joined: date | None = None


def test_validate_csv_positional_types():
    assert _one(User, "1,alice,2020-01-02\n") == User(1, "alice", date(2020, 1, 2))


def test_validate_csv_empty_cell_null():
    assert _one(User, "2,bob,\n") == User(2, "bob", None)


def test_validate_csv_null_values_option():
    assert User.struct_validate_csv(
        next(_reader("3,carol,NA\n")), null_values=("NA",)
    ) == User(3, "carol", None)


def test_validate_csv_null_values_empty_disables_mapping():
    class T(st.Struct):
        name: str

    assert T.struct_validate_csv(next(_reader('""\n')), null_values=()) == T("")
    with pytest.raises(st.ValidationError):
        T.struct_validate_csv(next(_reader('""\n')))


def test_validate_csv_rejects_bare_string_null_values():
    with pytest.raises(TypeError, match="sequence of strings"):
        User.struct_validate_csv(next(_reader("3,carol,NA\n")), null_values="NA")


def test_validate_csv_explicit_empty_null_values_matches_default():
    assert User.struct_validate_csv(
        next(_reader("2,bob,\n")), null_values=("",)
    ) == User(2, "bob", None)


def test_validate_csv_iterates_rows():
    records = [User.struct_validate_csv(row) for row in _reader("1,alice,\n2,bob,\n")]
    assert records == [User(1, "alice"), User(2, "bob")]


def test_validate_csv_empty_reader_is_empty():
    assert [User.struct_validate_csv(row) for row in _reader("")] == []


def test_validate_csv_propagates_reader_error():
    import csv

    class Boom:
        def __iter__(self):
            return self

        def __next__(self):
            raise csv.Error("boom")

    with pytest.raises(csv.Error, match="boom"):
        [User.struct_validate_csv(row) for row in Boom()]


def test_validate_csv_propagates_decode_stopiteration():
    class Boom(st.Struct):
        x: int

        def __post_init__(self):
            raise StopIteration

    with pytest.raises(StopIteration):
        Boom.struct_validate_csv(["1"])


def test_validate_csv_custom_delimiter():
    assert _one(User, "1;alice;2020-01-02\n", delimiter=";") == User(
        1, "alice", date(2020, 1, 2)
    )


def test_validate_csv_reader_quotechar():
    class Q(st.Struct):
        a: str
        b: str

    assert _one(Q, "'a,b',x\n", quotechar="'") == Q("a,b", "x")


def test_validate_csv_caller_decodes_encoding():
    assert _one(User, "4,caf\xe9,\n") == User(4, "café", None)


def test_validate_csv_rejects_nested_field():
    class W(st.Struct):
        items: list[int]

    with pytest.raises(st.ValidationError):
        W.struct_validate_csv(next(_reader("1\n")))


class Rec(st.Struct):
    a: int
    b: str
    c: bool
    d: date | None = None


def test_dump_csv_one_row_and_roundtrip():
    rec = Rec(1, "alice", True, date(2020, 1, 2))
    stream = io.StringIO(newline="")
    _writer(stream).writerow(rec.struct_dump_csv())
    assert stream.getvalue() == "1,alice,true,2020-01-02\n"
    assert _one(Rec, stream.getvalue()) == rec


def test_dump_csv_quoting_and_none():
    stream = io.StringIO(newline="")
    _writer(stream).writerow(Rec(2, 'x,y"z', False, None).struct_dump_csv())
    assert stream.getvalue() == '2,"x,y""z",false,\n'


def test_dump_csv_enum_and_bytes_roundtrip():
    from enum import Enum

    class Color(str, Enum):
        RED = "red"

    class T(st.Struct):
        c: Color
        b: bytes

    t = T(Color.RED, b"\x00\x01")
    stream = io.StringIO(newline="")
    _writer(stream).writerow(t.struct_dump_csv())
    assert stream.getvalue() == "red,AAE=\n"
    assert _one(T, stream.getvalue()) == t


def test_dump_csv_int_and_plain_enum_roundtrip():
    from enum import Enum, IntEnum

    class Level(IntEnum):
        LOW = 1
        HIGH = 2

    class Flavor(Enum):
        SWEET = "sweet"

    class E(st.Struct):
        level: Level
        flavor: Flavor

    e = E(Level.HIGH, Flavor.SWEET)
    stream = io.StringIO(newline="")
    _writer(stream).writerow(e.struct_dump_csv())
    assert stream.getvalue() == "2,sweet\n"
    assert _one(E, stream.getvalue()) == e


def test_dump_csv_rejects_nested():
    class W(st.Struct):
        items: list[int]

    with pytest.raises(st.SerializationError):
        W([1, 2]).struct_dump_csv()


def test_dump_csv_omit_defaults_emits_all_columns():
    class D(st.Struct):
        struct_config = st.StructConfig(omit_defaults=True)

        a: int
        b: int = 7

    d = D(1)
    stream = io.StringIO(newline="")
    _writer(stream).writerow(d.struct_dump_csv())
    assert stream.getvalue() == "1,7\n"
    assert _one(D, stream.getvalue()) == d


def test_dump_csv_array_like_emits_single_row():
    class A(st.Struct):
        struct_config = st.StructConfig(array_like=True)

        a: int
        b: str

    x = A(1, "x")
    stream = io.StringIO(newline="")
    _writer(stream).writerow(x.struct_dump_csv())
    assert stream.getvalue() == "1,x\n"
    assert _one(A, stream.getvalue()) == x


def test_validate_csv_ignores_extra_cells():
    assert _one(Row, "1,alice,2.0,junk\n") == Row(1, "alice", 2.0)


def test_validate_csv_required_empty_cell_errors():
    with pytest.raises(st.ValidationError):
        Row.struct_validate_csv(next(_reader("1,,\n")))


def test_validate_csv_error_path_includes_field_name():
    with pytest.raises(st.ValidationError, match=r"\$\.name"):
        Row.struct_validate_csv(next(_reader("1,,\n")))


def test_validate_csv_uuid_decimal_datetime_timedelta_roundtrip():
    class T(st.Struct):
        uid: UUID
        dec: Decimal
        dt: datetime
        td: timedelta

    t = T(
        UUID("12345678-1234-5678-1234-567812345678"),
        Decimal("1.50"),
        datetime(2020, 1, 2, 3, 4, 5),
        timedelta(seconds=90),
    )
    stream = io.StringIO(newline="")
    _writer(stream).writerow(t.struct_dump_csv())
    assert _one(T, stream.getvalue()) == t


def test_validate_csv_path_ip_roundtrip():
    class T(st.Struct):
        p: Path
        ip4: IPv4Address
        ip6: IPv6Address
        net4: IPv4Network
        iface6: IPv6Interface

    t = T(
        Path("/tmp/a"),
        IPv4Address("1.2.3.4"),
        IPv6Address("::1"),
        IPv4Network("1.2.3.0/24"),
        IPv6Interface("::1/128"),
    )
    stream = io.StringIO(newline="")
    _writer(stream).writerow(t.struct_dump_csv())
    assert _one(T, stream.getvalue()) == t


def test_validate_csv_rejects_struct_typed_field():
    class Inner(st.Struct):
        x: int

    class Outer(st.Struct):
        inner: Inner
        y: int

    with pytest.raises(st.ValidationError):
        Outer.struct_validate_csv(next(_reader("1,2\n")))
    with pytest.raises(st.SerializationError):
        Outer(Inner(1), 2).struct_dump_csv()


def test_csv_ignores_aliases_uses_declaration_order():
    class Aliased(st.Struct):
        real: Annotated[int, st.Field(alias="other")]
        name: str

    assert _one(Aliased, "1,x\n") == Aliased(1, "x")
    stream = io.StringIO(newline="")
    _writer(stream).writerow(Aliased(1, "x").struct_dump_csv())
    assert stream.getvalue() == "1,x\n"
    assert _one(Aliased, stream.getvalue()) == Aliased(1, "x")


def test_csv_honors_serializer_load_and_dump():
    class S(st.Struct):
        d: Annotated[
            date,
            st.Validator(lambda s: datetime.strptime(s, "%Y/%m/%d").date()), st.Serializer(lambda d: d.strftime("%Y/%m/%d")),
        ]
        n: int

    s = _one(S, "2020/01/02,7\n")
    assert s == S(date(2020, 1, 2), 7)

    stream = io.StringIO(newline="")
    _writer(stream).writerow(s.struct_dump_csv())
    assert stream.getvalue() == "2020/01/02,7\n"
    assert _one(S, stream.getvalue()) == s


def test_validate_csv_enforces_constraints():
    class C(st.Struct):
        n: Annotated[int, st.NumericConstraint(ge=0)]
        code: Annotated[str, st.StrConstraint(min_length=3)]

    assert _one(C, "5,abc\n") == C(5, "abc")

    with pytest.raises(st.ValidationError, match=r"\$\.n"):
        _one(C, "-1,abc\n")
    with pytest.raises(st.ValidationError, match=r"\$\.code"):
        _one(C, "5,ab\n")


def test_csv_array_like_tag_first_cell_and_roundtrip():
    class Get(st.Struct):
        struct_config = st.StructConfig(tag=True, array_like=True)
        key: str

    g = Get("my key")
    assert g.struct_dump_csv() == ["Get", "my key"]
    stream = io.StringIO(newline="")
    _writer(stream).writerow(g.struct_dump_csv())
    assert stream.getvalue() == "Get,my key\n"
    assert _one(Get, stream.getvalue()) == g


def test_csv_array_like_tag_mismatch():
    class Get(st.Struct):
        struct_config = st.StructConfig(tag=True, array_like=True)
        key: str

    with pytest.raises(st.ValidationError, match=r"\$\[0\]"):
        _one(Get, "Put,my key\n")


def test_csv_array_like_tag_mismatch_non_str_cell():
    class Get(st.Struct):
        struct_config = st.StructConfig(tag=True, array_like=True)
        key: str

    for cell in (b"Put", 1, None, 1.5, (1,)):
        with pytest.raises(st.ValidationError, match=r"\$\[0\]"):
            Get.struct_validate_csv([cell, "my key"])


def test_csv_array_like_missing_tag():
    class Get(st.Struct):
        struct_config = st.StructConfig(tag=True, array_like=True)
        key: str

    with pytest.raises(st.ValidationError):
        Get.struct_validate_csv(next(_reader("\n")))


def test_csv_object_form_tag_ignored():
    class Get(st.Struct):
        struct_config = st.StructConfig(tag=True)
        key: str

    assert Get("my key").struct_dump_csv() == ["my key"]
    assert _one(Get, "my key\n") == Get("my key")


class NullRow(st.Struct):
    name: str | None = None
    count: int = 0


def test_validate_csv_null_values_multiple():
    null_values = ("NA", "N/A", "-")
    for token in null_values:
        assert NullRow.struct_validate_csv(
            [token, "1"], null_values=null_values
        ) == NullRow(None, 1)


def test_validate_csv_null_values_non_string_item_errors():
    with pytest.raises(
        TypeError, match="sequence of strings, found an item of type"
    ):
        NullRow.struct_validate_csv(["1", "1"], null_values=(1,))


def test_validate_csv_null_values_accepts_generator():
    tokens = (token for token in ("NA", "N/A"))
    assert NullRow.struct_validate_csv(
        ["NA", "1"], null_values=tokens
    ) == NullRow(None, 1)


def test_validate_csv_null_values_required_field():
    class Required(st.Struct):
        v: int

    with pytest.raises(st.ValidationError, match="Expected `int`, got `null`"):
        Required.struct_validate_csv(["N/A"], null_values=("N/A",))


def test_validate_csv_unknown_kwarg_errors():
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        NullRow.struct_validate_csv(["x", "1"], bogus=True)


class StrictRow(st.Struct):
    struct_config = st.StructConfig(forbid_unknown_fields=True)
    id: int
    name: str


def test_validate_csv_forbid_unknown_fields_rejects_extra_cells():
    with pytest.raises(
        st.ValidationError,
        match=r"Expected a row of at most 2 cells, got 3",
    ):
        StrictRow.struct_validate_csv(["1", "alice", "extra"])


def test_validate_csv_extra_cells_ignored_by_default_for_tagged_row():
    class TaggedRow(st.Struct):
        struct_config = st.StructConfig(array_like=True, tag="TaggedRow")
        a: int
        b: int

    assert TaggedRow.struct_validate_csv(
        ["TaggedRow", "1", "2", "extra"]
    ) == TaggedRow(1, 2)


def test_validate_csv_forbid_unknown_fields_exact_length_ok():
    assert StrictRow.struct_validate_csv(["1", "alice"]) == StrictRow(1, "alice")


def test_validate_csv_forbid_unknown_fields_allows_short_row_with_defaults():
    class T(st.Struct):
        struct_config = st.StructConfig(forbid_unknown_fields=True)
        a: int
        b: int = 5

    assert T.struct_validate_csv(["1"]) == T(1, 5)


def test_validate_csv_forbid_unknown_fields_accepts_tuple_rows():
    assert StrictRow.struct_validate_csv(("1", "alice")) == StrictRow(1, "alice")


def test_validate_csv_forbid_unknown_fields_tagged_row():
    class TaggedRow(st.Struct):
        struct_config = st.StructConfig(
            array_like=True,
            tag="TaggedRow",
            forbid_unknown_fields=True,
        )
        a: int
        b: int

    assert TaggedRow.struct_validate_csv(["TaggedRow", "1", "2"]) == TaggedRow(1, 2)
    with pytest.raises(
        st.ValidationError,
        match=r"Expected a row of at most 3 cells, got 4",
    ):
        TaggedRow.struct_validate_csv(["TaggedRow", "1", "2", "extra"])


def test_validate_csv_forbid_unknown_fields_rejects_tuple_with_extra_cells():
    with pytest.raises(
        st.ValidationError,
        match=r"Expected a row of at most 2 cells, got 3",
    ):
        StrictRow.struct_validate_csv(("1", "alice", "extra"))


def test_validate_csv_forbid_unknown_fields_tagged_short_row_errors():
    class TaggedRow(st.Struct):
        struct_config = st.StructConfig(
            array_like=True,
            tag="TaggedRow",
            forbid_unknown_fields=True,
        )
        a: int
        b: int

    with pytest.raises(st.ValidationError, match="missing required field `a`"):
        TaggedRow.struct_validate_csv(["TaggedRow"])
    with pytest.raises(st.ValidationError, match="missing required field `b`"):
        TaggedRow.struct_validate_csv(["TaggedRow", "1"])


def test_validate_csv_forbid_unknown_fields_skips_post_init_on_reject():
    calls = []

    class T(st.Struct):
        struct_config = st.StructConfig(forbid_unknown_fields=True)
        a: int

        def __post_init__(self):
            calls.append(1)

    with pytest.raises(
        st.ValidationError,
        match=r"Expected a row of at most 1 cells, got 2",
    ):
        T.struct_validate_csv(["1", "extra"])
    assert calls == []


def test_validate_csv_forbid_unknown_fields_error_beats_post_init_error():
    class T(st.Struct):
        struct_config = st.StructConfig(forbid_unknown_fields=True)
        a: int

        def __post_init__(self):
            raise ValueError("post init boom")

    with pytest.raises(
        st.ValidationError,
        match=r"Expected a row of at most 1 cells, got 2",
    ):
        T.struct_validate_csv(["1", "extra"])
