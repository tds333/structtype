import base64
import dataclasses
import datetime
import decimal
import enum
import gc
import ipaddress
import itertools
import json
import math
import os
import pathlib
import string
import subprocess
import sys
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import (
    Annotated,
    Any,
    Generic,
    Literal,
    NamedTuple,
    Optional,
    TypedDict,
    TypeVar,
    Union,
)

import pytest
from structtype._core import (
    JSONDecoder,
    JSONEncoder,
    _json_decode,
    _json_encode,
)

import structtype
from structtype import Serializer, Struct, StructConfig, Validator

from .utils import emscripten_stack_limited, requires_subprocess, unmaterialized_str

UTC = datetime.timezone.utc


class FruitInt(enum.IntEnum):
    APPLE = -1
    BANANA = 2


class FruitStr(enum.Enum):
    APPLE = "apple"
    BANANA = "banana"


class Person(structtype.Struct):
    first: str
    last: str
    age: int
    prefect: bool = False


class PersonArray(structtype.Struct):
    struct_config = StructConfig(array_like=True)
    first: str
    last: str
    age: int
    prefect: bool = False


class Node(structtype.Struct):
    left: Optional["Node"] = None
    right: Optional["Node"] = None


class Custom:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def __eq__(self, other):
        return self.x == other.x and self.y == other.y


class TestInvalidJSONTypes:
    def test_invalid_type_union(self):
        literal = Literal["a", "b"]
        types = [
            FruitStr,
            literal,
            str,
            datetime.datetime,
            datetime.date,
            bytes,
            bytearray,
        ]
        for length in [2, 3, 4]:
            for types in itertools.combinations(types, length):
                if set(types) in ({bytes, bytearray}, {str, literal}):
                    continue
                with pytest.raises(TypeError, match="not supported"):
                    JSONDecoder(Union[types])

    def test_invalid_dict_key_type_errors_at_runtime(self):
        # We used to check this statically at TypeNode build time, but this was
        # a pain. We now just ensure invalid types error at runtime.
        with pytest.raises(
            structtype.ValidationError, match="Expected `array`, got `str`"
        ):
            _json_decode(b'{"x": 1}', type=dict[tuple[int, int], int])


class TestEncodeFunction:
    def test_encode(self):
        assert _json_encode(1) == b"1"

    def test_encode_error(self):
        with pytest.raises(structtype.SerializationError):
            _json_encode(object())

    def test_encode_large_object(self):
        """Check that buffer resize works"""
        data = "x" * 4097
        assert _json_encode(data) == f'"{data}"'.encode()

    def test_encode_no_enc_hook(self):
        class Foo:
            pass

        with pytest.raises(
            structtype.SerializationError,
            match="Encoding objects of type Foo is unsupported",
        ):
            _json_encode(Foo())

    def test_encode_parse_arguments_errors(self):
        with pytest.raises(TypeError, match="Missing 1 required argument"):
            _json_encode()

        with pytest.raises(TypeError, match="Extra positional arguments"):
            _json_encode(1, lambda x: None)

        with pytest.raises(TypeError, match="Extra positional arguments"):
            _json_encode(1, 2, 3)

        with pytest.raises(TypeError, match="Extra keyword arguments"):
            _json_encode(1, bad=1)


class TestEncoderMisc:
    def rec_obj1(self):
        o = []
        o.append(o)
        return o

    def rec_obj2(self):
        o = ([],)
        o[0].append(o)
        return o

    def rec_obj3(self):
        o = {}
        o["a"] = o
        return o

    def rec_obj4(self):
        class Box(structtype.Struct):
            a: "Box"

        o = Box(None)
        o.a = o
        return o

    @pytest.mark.parametrize("case", [1, 2, 3, 4])
    @emscripten_stack_limited
    def test_encode_infinite_recursive_object_errors(self, case):
        enc = JSONEncoder()
        o = getattr(self, "rec_obj%d" % case)()
        with pytest.raises(RecursionError):
            enc.encode(o)

    def test_encode_no_enc_hook(self):
        class Foo:
            pass

        with pytest.raises(
            structtype.SerializationError,
            match="Encoding objects of type Foo is unsupported",
        ):
            enc = JSONEncoder()
            enc.encode(Foo())


class TestDecodeFunction:
    def test_decode(self):
        assert _json_decode(b"[1, 2, 3]") == [1, 2, 3]

    def test_decode_from_str(self):
        assert _json_decode("[1, 2, 3]") == [1, 2, 3]

        with pytest.raises(structtype.ValidationError, match="truncated"):
            assert _json_decode("[1, 2, 3")

    def test_decode_type_keyword(self):
        assert _json_decode(b"[1, 2, 3]", type=set[int]) == {1, 2, 3}

        with pytest.raises(structtype.ValidationError):
            assert _json_decode(b"[1, 2, 3]", type=set[str])

    def test_decode_type_any(self):
        assert _json_decode(b"[1, 2, 3]", type=Any) == [1, 2, 3]

    @pytest.mark.parametrize("array_like", [False, True])
    def test_decode_type_struct(self, array_like):
        class Point(structtype.Struct):
            struct_config = StructConfig(array_like=array_like)
            x: int
            y: int

        msg = _json_encode(Point(1, 2))

        for _ in range(2):
            assert _json_decode(msg, type=Point) == Point(1, 2)

    def test_decode_type_struct_invalid_type(self):
        class Test(structtype.Struct):
            x: 1

        with pytest.raises(TypeError):
            _json_decode(b"{}", type=Test)

    def test_decode_invalid_type(self):
        with pytest.raises(TypeError, match="Type '1' is not supported"):
            _json_decode(b"[]", type=1)

    def test_decode_invalid_buf(self):
        with pytest.raises(TypeError):
            _json_decode(1)

    def test_decode_parse_arguments_errors(self):
        buf = b"[1, 2, 3]"

        with pytest.raises(TypeError, match="Missing 1 required argument"):
            _json_decode()

        with pytest.raises(TypeError, match="Extra positional arguments"):
            _json_decode(buf, list[int])

        with pytest.raises(TypeError, match="Extra positional arguments"):
            _json_decode(buf, 2, 3)

        with pytest.raises(TypeError, match="Extra keyword arguments"):
            _json_decode(buf, bad=1)

        with pytest.raises(TypeError, match="Extra keyword arguments"):
            _json_decode(buf, type=list[int], extra=1)

    def test_decode_with_trailing_characters_errors(self):
        with pytest.raises(structtype.ValidationError):
            _json_decode(b'[1, 2, 3]"trailing"')


class TestDecoderMisc:
    def test_decode_from_str(self):
        dec = JSONDecoder()
        assert dec.decode("[1, 2, 3]") == [1, 2, 3]

        with pytest.raises(structtype.ValidationError, match="truncated"):
            assert dec.decode("[1, 2, 3")

    def test_decoder_type_attribute(self):
        dec = JSONDecoder()
        assert dec.type is Any

        dec = JSONDecoder(int)
        assert dec.type is int

    def test_decoder_repr(self):
        typ = list[dict[str, float]]
        dec = JSONDecoder(typ)
        expected = f"structtype.json.Decoder({typ!r})"
        assert repr(dec) == expected

        dec = JSONDecoder()
        assert repr(dec) == f"structtype.json.Decoder({Any!r})"

    def test_decode_with_trailing_characters_errors(self):
        dec = JSONDecoder()

        with pytest.raises(structtype.ValidationError):
            dec.decode(b'[1, 2, 3]"trailing"')

    def test_decoder_rejects_float_hook(self):
        with pytest.raises(TypeError):
            JSONDecoder(float_hook=decimal.Decimal)


class TestBoolAndNone:
    def test_encode_none(self):
        assert _json_encode(None) == b"null"

    def test_decode_none(self):
        assert _json_decode(b"null") is None
        assert _json_decode(b"   null   ") is None

    @pytest.mark.parametrize("s", [b"nul", b"nulll", b"nuul", b"nulp"])
    def test_decode_none_malformed(self, s):
        with pytest.raises(structtype.ValidationError):
            _json_decode(s)

    def test_decode_none_typed(self):
        with pytest.raises(
            structtype.ValidationError, match="Expected `int | null`, got `str`"
        ):
            _json_decode(b'"test"', type=int | None)

    def test_encode_true(self):
        assert _json_encode(True) == b"true"

    def test_decode_true(self):
        assert _json_decode(b"true") is True
        assert _json_decode(b"   true   ") is True

    @pytest.mark.parametrize("s", [b"tru", b"truee", b"trru", b"trup"])
    def test_decode_true_malformed(self, s):
        with pytest.raises(structtype.ValidationError):
            _json_decode(s)

    def test_encode_false(self):
        assert _json_encode(False) == b"false"

    def test_decode_false(self):
        assert _json_decode(b"false") is False
        assert _json_decode(b"   false   ") is False

    @pytest.mark.parametrize("s", [b"fals", b"falsee", b"faase", b"falsp"])
    def test_decode_false_malformed(self, s):
        with pytest.raises(structtype.ValidationError):
            _json_decode(s)

    def test_decode_bool_typed(self):
        with pytest.raises(
            structtype.ValidationError, match="Expected `bool`, got `str`"
        ):
            _json_decode(b'"test"', type=bool)


class TestStrings:
    STRINGS = [
        ("", b'""'),
        ("a", b'"a"'),
        (" a b c d", b'" a b c d"'),
        ("123 á 456", b'"123 \xc3\xa1 456"'),
        ("á 456", b'"\xc3\xa1 456"'),
        ("123 á", b'"123 \xc3\xa1"'),
        ("123 𝄞 456", b'"123 \xf0\x9d\x84\x9e 456"'),
        ("𝄞 456", b'"\xf0\x9d\x84\x9e 456"'),
        ("123 𝄞", b'"123 \xf0\x9d\x84\x9e"'),
        ('123 \b\n\f\r\t"\\ 456', b'"123 \\b\\n\\f\\r\\t\\"\\\\ 456"'),
        ('\b\n\f\r\t"\\ 456', b'"\\b\\n\\f\\r\\t\\"\\\\ 456"'),
        ('123 \b\n\f\r\t"\\', b'"123 \\b\\n\\f\\r\\t\\"\\\\"'),
        ("123 \x01\x02\x03 456", b'"123 \\u0001\\u0002\\u0003 456"'),
        ("\x01\x02\x03 456", b'"\\u0001\\u0002\\u0003 456"'),
        ("123 \x01\x02\x03", b'"123 \\u0001\\u0002\\u0003"'),
    ]

    @pytest.mark.parametrize("decoded, encoded", STRINGS)
    def test_encode_str(self, decoded, encoded):
        assert _json_encode(decoded) == encoded

    @pytest.mark.parametrize("length", [*range(1, 17), 25, 33, 63, 255])
    @pytest.mark.parametrize("esc1", ["\n", "\x01"])
    @pytest.mark.parametrize("esc2", ["\n", "\x01"])
    @pytest.mark.parametrize("adjacent", [False, True])
    def test_encode_str_unroll_escapes(self, length, esc1, esc2, adjacent):
        """Exercise all the branches in the unrolled loops in the JSON str
        encoding functions"""
        base = list(itertools.islice(itertools.cycle(string.ascii_letters), length))
        if adjacent:

            def gen():
                for i in range(length - 1):
                    s = base.copy()
                    s[i] = esc1
                    s[i + 1] = esc2
                    yield "".join(s)

        else:

            def gen():
                for i in range(length):
                    s = base.copy()
                    s[i] = esc1
                    if i + 2 < length:
                        s[i + 2] = esc2
                    else:
                        s[0] = esc2
                    yield "".join(s)

        for s in gen():
            sol = json.dumps(s, ensure_ascii=False).encode("utf-8")
            res = _json_encode(s)
            assert res == sol

    @pytest.mark.parametrize("decoded, encoded", STRINGS)
    def test_decode_str(self, decoded, encoded):
        assert _json_decode(encoded) == decoded

    @pytest.mark.parametrize(
        "decoded, encoded",
        [
            ("123 Á 456", b'"123 \\u00C1 456"'),
            ("Á 456", b'"\\u00C1 456"'),
            ("123 Á", b'"123 \\u00C1"'),
            ("123 𝄞 456", b'"123 \\ud834\\udd1e 456"'),
            ("𝄞 456", b'"\\ud834\\udd1e 456"'),
            ("123 𝄞", b'"123 \\ud834\\udd1e"'),
            ("123 𝄞 456", b'"123 \\uD834\\uDD1E 456"'),
        ],
    )
    def test_decode_str_unicode_escapes(self, decoded, encoded):
        assert _json_decode(encoded) == decoded

    @pytest.mark.parametrize(
        "s, error",
        [
            (b'"\\u00cz 123"', "invalid character in unicode escape"),
            (b'"\\ud834\\uddz0 123"', "invalid character in unicode escape"),
            (b'"\\ud834"', "truncated"),
            (b'"\\ud834 1234567"', "unexpected end of escaped utf-16 surrogate pair"),
            (b'"\\udc00"', "invalid utf-16 surrogate pair"),
            (b'"\\udfff"', "invalid utf-16 surrogate pair"),
            (b'"\\ud834\\udb99"', "invalid utf-16 surrogate pair"),
            (b'"\\ud834\\ue000"', "invalid utf-16 surrogate pair"),
            (b'"\\v"', "invalid escape character in string"),
        ],
    )
    def test_decode_str_malformed_escapes(self, s, error):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s)

    def test_decode_str_invalid_byte(self):
        with pytest.raises(structtype.ValidationError, match="invalid character"):
            _json_decode(b'"123 \x00 456"')

        with pytest.raises(structtype.ValidationError, match="invalid character"):
            _json_decode(b'"123 \x01 456"')

    def test_decode_str_missing_closing_quote(self):
        with pytest.raises(structtype.ValidationError, match="truncated"):
            _json_decode(b'"test')

    @pytest.mark.parametrize("length", range(10))
    @pytest.mark.parametrize("in_list", [False, True])
    @pytest.mark.parametrize("unicode", [False, True])
    @pytest.mark.parametrize("escape", [False, True])
    def test_decode_str_lengths(self, length, in_list, unicode, escape):
        """A test designed to get full coverage of the unrolled loops in the
        string parsing routine"""
        if unicode:
            prefix = "𝄞\nÁ\t\n𝄞Á" if escape else "𝄞Á"
        else:
            prefix = "a\nb\t\ncd" if escape else ""
        s = prefix + string.ascii_letters[:length]
        sol = [s, 1] if in_list else s
        buf = _json_encode(sol)
        res = _json_decode(buf)
        assert res == sol

        left, _, right = buf.rpartition(b'"')
        buf2 = left + b'\x01"' + right
        with pytest.raises(structtype.ValidationError, match="invalid character"):
            _json_decode(buf2)

        # Test str skipping
        class Test(structtype.Struct):
            x: int

        buf3 = _json_encode({"y": sol, "x": 1})
        _json_decode(buf3, type=Test)

    @pytest.mark.parametrize("length", [7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65])
    @pytest.mark.parametrize("special", ['"', "\\", "\x01", "é", "𝄞"])
    def test_encode_str_scan_boundaries(self, length, special):
        """Place a special byte at every offset across wide-scan boundaries."""
        base = ["a"] * length
        for i in range(length):
            s = base.copy()
            s[i] = special
            s = "".join(s)
            assert _json_encode(s) == json.dumps(s, ensure_ascii=False).encode("utf-8")

    @pytest.mark.parametrize("length", [7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65])
    def test_decode_str_scan_boundaries(self, length):
        base = "a" * length
        for i in range(length):
            for special in ("é", "𝄞", "/", "z"):
                s = base[:i] + special + base[i + 1 :]
                buf = json.dumps(s, ensure_ascii=False).encode("utf-8")
                assert _json_decode(buf) == s
            for control in (b"\x01", b"\x1f", b"\x00"):
                raw = base.encode()[:i] + control + base.encode()[i + 1 :]
                with pytest.raises(structtype.ValidationError, match="invalid character"):
                    _json_decode(b'"' + raw + b'"')

    @pytest.mark.parametrize("length", [7, 8, 9, 15, 16, 17, 31, 32, 33])
    def test_decode_str_escape_every_offset(self, length):
        base = "a" * length
        for i in range(length):
            for esc in ('\\"', "\\\\", "\\n", "\\u0041", "\\uD834\\uDD1E"):
                raw = (base[:i] + base[i + 1 :]).encode()
                buf = b'"' + raw[:i] + esc.encode() + raw[i:] + b'"'
                out = _json_decode(buf)
                expected = base[:i] + json.loads(b'"' + esc.encode() + b'"') + base[i + 1 :]
                assert out == expected


class TestWideStructAliasLookup:
    @staticmethod
    def _make(nfields, **namespace):
        annotations = {f"f{i}": int for i in range(nfields)}
        namespace.setdefault("__annotations__", annotations)
        return structtype.StructMeta("Wide", (structtype.Struct,), namespace)

    @pytest.mark.parametrize("nfields", [12, 13, 20, 64])
    def test_reverse_order_and_dict(self, nfields):
        cls = self._make(nfields)
        keys = [f"f{i}" for i in range(nfields)]
        data = {key: i for i, key in enumerate(reversed(keys))}
        buf = json.dumps(data).encode("utf-8")

        obj = cls.struct_validate_json(buf)
        assert [getattr(obj, key) for key in keys] == [data[key] for key in keys]

        obj2 = cls.struct_validate(data)
        assert obj2 == obj

    @pytest.mark.parametrize("nfields", [13, 20])
    def test_unknown_field_ignored(self, nfields):
        cls = self._make(nfields)
        data = {f"f{i}": i for i in range(nfields)}
        data["unknown"] = 1
        obj = cls.struct_validate_json(json.dumps(data).encode("utf-8"))
        assert obj.f0 == 0

    def test_non_ascii_alias(self):
        annotations = {f"f{i}": int for i in range(12)}
        annotations["é"] = int
        cls = self._make(12, __annotations__=annotations)
        data = {f"f{i}": i for i in range(12)}
        data["é"] = 99
        obj = cls.struct_validate_json(json.dumps(data).encode("utf-8"))
        assert obj.é == 99

    def test_tag_and_unknown_forbidden(self):
        nfields = 16
        cls = self._make(
            nfields,
            struct_config=StructConfig(tag=True, forbid_unknown_fields=True),
        )
        data = {"type": "Wide", **{f"f{i}": i for i in range(nfields)}}
        obj = cls.struct_validate_json(json.dumps(data).encode("utf-8"))
        assert obj.f15 == 15

        data["nope"] = 1
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(json.dumps(data).encode("utf-8"))


def test_non_ascii_tag_validation():
    tag = "caf" + "\u00e9"

    class Msg(Struct):
        struct_config = StructConfig(tag=tag)
        x: int

    assert Msg.struct_validate_json(
        json.dumps({"type": tag, "x": 5}, ensure_ascii=False).encode("utf-8")
    ) == Msg(5)
    with pytest.raises(structtype.ValidationError):
        Msg.struct_validate_json(json.dumps({"type": "", "x": 5}).encode("utf-8"))


def test_non_ascii_tag_validation_array_like():
    tag = "caf" + "\u00e9"

    class Arr(Struct):
        struct_config = StructConfig(tag=tag, array_like=True)
        x: int

    assert Arr.struct_validate_json(
        json.dumps([tag, 5], ensure_ascii=False).encode("utf-8")
    ) == Arr(5)
    with pytest.raises(structtype.ValidationError):
        Arr.struct_validate_json(json.dumps(["", 5]).encode("utf-8"))


def test_decode_int64_min():
    assert _json_decode(b"-9223372036854775808", type=int) == -(2**63)


def test_lax_decode_int64_min_from_string():
    class M(Struct):
        v: int

    assert M.struct_validate({"v": "-9223372036854775808"}, strict=False).v == -(2**63)


def test_str_subclass_accepted_as_json_input():
    class S(str):
        pass

    class A(Struct):
        x: int

    assert A.struct_validate_json(S('{"x": 1}')) == A(1)
    assert _json_decode(S("[1, 2]")) == [1, 2]


class TestBinary:
    @pytest.mark.parametrize(
        "x", [b"", b"a", b"ab", b"abc", b"abcd", b"abcde", b"abcdef", b"\x00\xff"]
    )
    @pytest.mark.parametrize("type", [bytes, bytearray, memoryview])
    def test_encode_binary(self, x, type):
        x = type(x)
        s = _json_encode(x)
        expected = b'"' + base64.b64encode(x) + b'"'
        assert s == expected

    @pytest.mark.parametrize(
        "x", [b"", b"a", b"ab", b"abc", b"abcd", b"abcde", b"abcdef", b"\x00\xff"]
    )
    @pytest.mark.parametrize("type", [bytes, bytearray, memoryview])
    def test_decode_binary(self, x, type):
        s = b'"' + base64.b64encode(x) + b'"'
        res = _json_decode(s, type=type)
        assert res == bytes(x)
        assert isinstance(res, type)

    @pytest.mark.parametrize("n", [1023, 1024, 1025])
    def test_roundtrip_random(self, n, rand):
        for _ in range(10):
            x = rand.bytes(n)
            s = _json_encode(x)
            x2 = _json_decode(s, type=bytes)
            assert x == x2

    @pytest.mark.parametrize(
        "s", [b'"Y"', b'"YQ"', b'"YQ="', b'"YQI"', b'"YQI=="', b'"YQJj="', b'"AB*D"']
    )
    def test_malformed_base64_encoding(self, s):
        with pytest.raises(
            structtype.ValidationError, match="Invalid base64 encoded string"
        ):
            _json_decode(s, type=bytes)


class TestDatetime:
    def test_encode_datetime(self):
        # All fields, zero padded
        x = datetime.datetime(1, 2, 3, 4, 5, 6, 7, UTC)
        s = _json_encode(x)
        assert s == b'"0001-02-03T04:05:06.000007Z"'

        # All fields, no zeros
        x = datetime.datetime(1234, 12, 31, 14, 56, 27, 123456, UTC)
        s = _json_encode(x)
        assert s == b'"1234-12-31T14:56:27.123456Z"'

    def test_encode_datetime_no_microsecond(self):
        x = datetime.datetime(1234, 12, 31, 14, 56, 27, 0, UTC)
        s = _json_encode(x)
        assert s == b'"1234-12-31T14:56:27Z"'

    def test_decode_datetime_max_epoch(self):
        class M(Struct):
            v: datetime.datetime

        out = M.struct_validate_json(b'{"v":253402300799}', strict=False)
        assert out.v == datetime.datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)

    @pytest.mark.parametrize("value", [253402300800, 253402300800.0])
    def test_decode_datetime_above_max_epoch(self, value):
        class M(Struct):
            v: datetime.datetime

        with pytest.raises(structtype.ValidationError, match="out of range"):
            M.struct_validate_json(json.dumps({"v": value}).encode(), strict=False)

    @pytest.mark.parametrize("value", [1e300, -1e300])
    def test_decode_datetime_huge_float(self, value):
        class M(Struct):
            v: datetime.datetime

        with pytest.raises(structtype.ValidationError, match="out of range"):
            M.struct_validate_json(json.dumps({"v": value}).encode(), strict=False)

    @pytest.mark.parametrize(
        "dt, sol",
        [
            (datetime.datetime(1, 2, 3, 4, 5, 6), b'"0001-02-03T04:05:06"'),
            (datetime.datetime(1234, 12, 31, 14, 56, 27, 0), b'"1234-12-31T14:56:27"'),
            (
                datetime.datetime(1234, 12, 31, 14, 56, 27, 7),
                b'"1234-12-31T14:56:27.000007"',
            ),
            (
                datetime.datetime(1234, 12, 31, 14, 56, 27, 123456),
                b'"1234-12-31T14:56:27.123456"',
            ),
        ],
    )
    def test_encode_datetime_naive(self, dt, sol):
        res = _json_encode(dt)
        assert res == sol

    @pytest.mark.parametrize(
        "offset",
        [
            datetime.timedelta(0),
            datetime.timedelta(days=0, seconds=30),
            datetime.timedelta(days=0, seconds=-30),
        ],
    )
    def test_encode_datetime_offset_is_appx_equal_to_utc(self, offset):
        tz = datetime.timezone(offset)
        x = datetime.datetime(1234, 12, 31, 14, 56, 27, 123456, tz)
        s = _json_encode(x)
        assert s == b'"1234-12-31T14:56:27.123456Z"'

    @pytest.mark.parametrize(
        "offset, expected",
        [
            (
                datetime.timedelta(days=1, seconds=-30),
                b'"1234-12-31T14:56:27.123456+23:59"',
            ),
            (
                datetime.timedelta(days=-1, seconds=30),
                b'"1234-12-31T14:56:27.123456-23:59"',
            ),
            (
                datetime.timedelta(minutes=19, seconds=32, microseconds=130000),
                b'"1234-12-31T14:56:27.123456+00:20"',
            ),
            (
                datetime.timedelta(days=1, microseconds=-1),
                b'"1234-12-31T14:56:27.123456+23:59"',
            ),
            (
                datetime.timedelta(days=-1, microseconds=1),
                b'"1234-12-31T14:56:27.123456-23:59"',
            ),
            (
                datetime.timedelta(days=1, seconds=-29),
                b'"1234-12-31T14:56:27.123456+23:59"',
            ),
            (
                datetime.timedelta(days=-1, seconds=29),
                b'"1234-12-31T14:56:27.123456-23:59"',
            ),
            (
                datetime.timedelta(seconds=86399),
                b'"1234-12-31T14:56:27.123456+23:59"',
            ),
        ],
    )
    def test_encode_datetime_offset_rounds_to_nearest_minute(self, offset, expected):
        tz = datetime.timezone(offset)
        x = datetime.datetime(1234, 12, 31, 14, 56, 27, 123456, tz)
        s = _json_encode(x)
        assert s == expected

    def test_encode_datetime_zoneinfo(self):
        import zoneinfo

        try:
            x = datetime.datetime(
                2023, 1, 2, 3, 4, 5, 678, zoneinfo.ZoneInfo("America/Chicago")
            )
        except zoneinfo.ZoneInfoNotFoundError:
            # Some envs in CI do not have `tzdata`:
            pytest.skip(reason="Failed to load timezone")
        sol = _json_encode(x.isoformat())
        res = _json_encode(x)
        assert res == sol

    @pytest.mark.parametrize(
        "dt",
        [
            "0001-02-03T04:05:06.000007",
            "0001-02-03T04:05:06.007",
            "0001-02-03T04:05:06",
            "2021-12-11T21:19:22.123456",
        ],
    )
    @pytest.mark.parametrize("suffix", ["Z", "+00:00", "-00:00"])
    def test_decode_datetime_utc(self, dt, suffix):
        dt += suffix
        exp = datetime.datetime.fromisoformat(dt.replace("Z", "+00:00"))
        s = f'"{dt}"'.encode()
        res = _json_decode(s, type=datetime.datetime)
        assert res == exp

    @pytest.mark.parametrize(
        "dt",
        [
            "2000-12-31T12:00:01",
            "2000-01-01T00:00:01",
            "2000-01-31T12:01:01",
            "2000-02-01T12:01:01",
            "2000-02-28T12:01:01",
            "2000-02-29T12:01:01",
            "2000-03-01T12:01:01",
        ],
    )
    @pytest.mark.parametrize("sign", ["-", "+"])
    @pytest.mark.parametrize("hour", [0, 8, 12, 16, 23])
    @pytest.mark.parametrize("minute", [0, 30])
    def test_decode_datetime_with_timezone(self, dt, sign, hour, minute):
        s = f"{dt}{sign}{hour:02}:{minute:02}"
        json_s = f'"{s}"'.encode()
        exp = datetime.datetime.fromisoformat(s)
        res = _json_decode(json_s, type=datetime.datetime)
        assert res == exp

    @pytest.mark.parametrize(
        "s",
        [
            "1234-01-02T03:04:05",
            "1234-01-02T03:04:05.123",
            "1234-01-02T03:04:05.123456",
        ],
    )
    def test_decode_datetime_naive(self, s):
        sol = datetime.datetime.fromisoformat(s)
        msg = f'"{s}"'.encode()
        res = _json_decode(msg, type=datetime.datetime)
        assert sol == res

    @pytest.mark.parametrize("t", ["T", "t"])
    @pytest.mark.parametrize("z", ["Z", "z"])
    def test_decode_datetime_not_case_sensitive(self, t, z):
        """Both T & Z can be upper/lowercase"""
        s = f'"0001-02-03{t}04:05:06.000007{z}"'.encode()
        exp = datetime.datetime(1, 2, 3, 4, 5, 6, 7, UTC)
        res = _json_decode(s, type=datetime.datetime)
        assert res == exp

    def test_decode_min_datetime(self):
        res = _json_decode(b'"0001-01-01T00:00:00Z"', type=datetime.datetime)
        exp = datetime.datetime.min.replace(tzinfo=UTC)
        assert res == exp

    def test_decode_max_datetime(self):
        res = _json_decode(b'"9999-12-31T23:59:59.999999Z"', type=datetime.datetime)
        exp = datetime.datetime.max.replace(tzinfo=UTC)
        assert res == exp

    @pytest.mark.parametrize(
        "msg, sol",
        [
            (
                b'"2022-01-02T03:04:05.1234564Z"',
                datetime.datetime(2022, 1, 2, 3, 4, 5, 123456, UTC),
            ),
            (
                b'"2022-01-02T03:04:05.1234565Z"',
                datetime.datetime(2022, 1, 2, 3, 4, 5, 123457, UTC),
            ),
            (
                b'"2022-01-02T03:04:05.12345650000000000001Z"',
                datetime.datetime(2022, 1, 2, 3, 4, 5, 123457, UTC),
            ),
            (
                b'"2022-01-02T03:04:05.9999995Z"',
                datetime.datetime(2022, 1, 2, 3, 4, 6, 0, UTC),
            ),
            (
                b'"2022-01-02T03:04:59.9999995Z"',
                datetime.datetime(2022, 1, 2, 3, 5, 0, 0, UTC),
            ),
            (
                b'"2022-01-02T03:59:59.9999995Z"',
                datetime.datetime(2022, 1, 2, 4, 0, 0, 0, UTC),
            ),
            (
                b'"2022-01-02T23:59:59.9999995Z"',
                datetime.datetime(2022, 1, 3, 0, 0, 0, 0, UTC),
            ),
            (
                b'"2022-02-28T23:59:59.9999995Z"',
                datetime.datetime(2022, 3, 1, 0, 0, 0, 0, UTC),
            ),
        ],
    )
    def test_decode_datetime_nanos(self, msg, sol):
        res = _json_decode(msg, type=datetime.datetime)
        assert res == sol

    @pytest.mark.parametrize(
        "lax, strict",
        [
            ("2022-01-02T03:04:05+0102", "2022-01-02T03:04:05+01:02"),
            ("2022-01-02T03:04:05-0102", "2022-01-02T03:04:05-01:02"),
            ("2022-01-02 03:04:05", "2022-01-02T03:04:05"),
        ],
    )
    def test_decode_datetime_rfc3339_relaxed(self, lax, strict):
        """structtype supports a few relaxations of the RFC3339 format."""
        sol = datetime.datetime.fromisoformat(strict)
        msg = _json_encode(lax)
        res = _json_decode(msg, type=datetime.datetime)
        assert res == sol

    @pytest.mark.parametrize(
        "s",
        [
            # Incorrect field lengths
            b'"001-02-03T04:05:06.000007Z"',
            b'"0001-2-03T04:05:06.000007Z"',
            b'"0001-02-3T04:05:06.000007Z"',
            b'"0001-02-03T4:05:06.000007Z"',
            b'"0001-02-03T04:5:06.000007Z"',
            b'"0001-02-03T04:05:6.000007Z"',
            b'"0001-02-03T04:05:06.000007+0:00"',
            b'"0001-02-03T04:05:06.000007+00:0"',
            b'"0001-02-03T04:05:06.000007+000"',
            # Trailing data
            b'"0001-02-03T04:05:06.000007+00:000"',
            b'"0001-02-03T04:05:06.000007+00000"',
            b'"0001-02-03T04:05:06.000007Z0"',
            b'"0001-02-03T04:05:06a"',
            b'"0001-02-03T04:05:06.000007a"',
            # NUL byte
            b'"0001-02-03T04:05:06\\u0000"',
            b'"0001-02-03T04:05:06\\u0000Z"',
            b'"0001-02-03T04:05:06.000007\\u0000+05:00"',
            # Truncated
            b'"0001-02-03T04:05:"',
            # Missing +/-
            b'"0001-02-03T04:05:06.00000700:00"',
            # Missing digits after decimal
            b'"0001-02-03T04:05:06."',
            b'"0001-02-03T04:05:06.Z"',
            # Invalid characters
            b'"000a-02-03T04:05:06.000007Z"',
            b'"0001-0a-03T04:05:06.000007Z"',
            b'"0001-02-0aT04:05:06.000007Z"',
            b'"0001-02-03T0a:05:06.000007Z"',
            b'"0001-02-03T04:0a:06.000007Z"',
            b'"0001-02-03T04:05:0a.000007Z"',
            b'"0001-02-03T04:05:06.00000aZ"',
            b'"0001-02-03T04:05:06.000007a"',
            b'"0001-02-03T04:05:06.000007+0a:00"',
            b'"0001-02-03T04:05:06.000007+00:0a"',
            b'"0001-02-03T04:05:06.000007+0a00"',
            b'"0001-02-03T04:05:06.000007+000a"',
            # Year out of range
            b'"0000-02-03T04:05:06.000007Z"',
            # Month out of range
            b'"0001-00-03T04:05:06.000007Z"',
            b'"0001-13-03T04:05:06.000007Z"',
            # Day out of range for month
            b'"0001-02-00T01:05:06.000007Z"',
            b'"0001-02-29T01:05:06.000007Z"',
            b'"2000-02-30T01:05:06.000007Z"',
            # Hour out of range
            b'"0001-02-03T24:05:06.000007Z"',
            # Minute out of range
            b'"0001-02-03T04:60:06.000007Z"',
            # Second out of range
            b'"0001-02-03T04:05:60.000007Z"',
            # Timezone hour out of range
            b'"0001-02-03T04:05:06.000007+24:00"',
            b'"0001-02-03T04:05:06.000007-24:00"',
            # Timezone minute out of range
            b'"0001-02-03T04:05:06.000007+00:60"',
            b'"0001-02-03T04:05:06.000007-00:60"',
        ],
    )
    def test_decode_datetime_malformed(self, s):
        with pytest.raises(structtype.ValidationError, match="Invalid RFC3339"):
            _json_decode(s, type=datetime.datetime)

    @pytest.mark.parametrize(
        "s",
        [
            b'"01:02:03\\u0000"',
            b'"01:02:03\\u0000Z"',
            b'"01:02:03.004\\u0000+05:06"',
        ],
    )
    def test_decode_time_nul(self, s):
        with pytest.raises(structtype.ValidationError, match="Invalid RFC3339"):
            _json_decode(s, type=datetime.time)


class TestIntegers:
    @pytest.mark.parametrize("ndigits", range(21))
    def test_encode_int(self, ndigits):
        if ndigits == 0:
            s = b"0"
        else:
            s = "".join(
                itertools.islice(itertools.cycle("123456789"), ndigits)
            ).encode()

        x = int(s)
        assert _json_encode(x) == s
        if 0 < ndigits < 20:
            assert _json_encode(-x) == b"-" + s

    @pytest.mark.parametrize("x", [-(2**63 + 1), -(2**63), 2**64 - 1, 2**64])
    def test_encode_big_integers(self, x):
        assert _json_encode(x) == str(x).encode()

    @pytest.mark.parametrize("ndigits", range(21))
    def test_decode_int(self, ndigits):
        if ndigits == 0:
            s = b"0"
        else:
            s = "".join(
                itertools.islice(itertools.cycle("123456789"), ndigits)
            ).encode()

        x = int(s)
        assert _json_decode(s) == x
        if 0 < ndigits < 20:
            assert _json_decode(b"-" + s) == -x

    @pytest.mark.parametrize("x", [2**63 - 1, 2**63, 2**63 + 1])
    def test_decode_int_19_digit_overflow_boundary(self, x):
        s = str(x).encode("utf-8")
        # Add extra trailing 0 to ensure no out-of-bounds reads
        buffer = memoryview(s + b"0")[:-1]
        assert _json_decode(buffer) == x

    @pytest.mark.parametrize("x", [-(2**63), 2**64 - 1])
    def test_decode_int_boundaries(self, x):
        s = str(x).encode()
        x2 = _json_decode(s)
        assert isinstance(x2, int)
        assert x2 == x

    @pytest.mark.parametrize(
        "x",
        [
            -(2**63) - 1,
            2**64,
            2**64 + 10**18,
            2**64 + 10**18 + 1,
            19999999999999999999,
            20000000000000000000,
            2**64 + 10**19,  # mantissa overflows to 20 digits
            2**64 + 10**19 - 1,
            -(2**64),
            -(2**64) + 10**18,
            -(2**64) + 10**18 + 1,
            -19999999999999999999,
            -20000000000000000000,
            -(2**64 + 10**19),
            -(2**64 + 10**19 - 1),
        ],
    )
    @pytest.mark.parametrize("type", [Any, int])
    def test_decode_big_int(self, x, type):
        s = str(x).encode()
        x2 = _json_decode(s, type=type)
        assert isinstance(x2, int)
        assert x2 == x

    @pytest.mark.parametrize("max_length", [None, 1000])
    def test_decode_big_int_max_length(self, max_length):
        if max_length is not None:
            orig = sys.get_int_max_str_digits()
            sys.set_int_max_str_digits(max_length)

            def cleanup():
                sys.set_int_max_str_digits(orig)

            s = "1" * (max_length + 1)
        else:
            cleanup = None
            s = "1" * 4301

        try:
            with pytest.raises(
                structtype.ValidationError, match="Integer value out of range"
            ):
                _json_decode(s, type=int)
        finally:
            if cleanup:
                cleanup()

    @pytest.mark.parametrize("s", [b"   123   ", b"   -123   "])
    def test_decode_int_whitespace(self, s):
        assert _json_decode(s) == int(s)

    @pytest.mark.parametrize("s", [b"- 123", b"-n123", b"1 2", b"12n3", b"123n"])
    def test_decode_int_malformed(self, s):
        with pytest.raises(structtype.ValidationError):
            _json_decode(s)

    def test_decode_int_converts_to_float_if_requested(self):
        x = _json_decode(b"123", type=float)
        assert isinstance(x, float)
        assert x == 123.0
        x = _json_decode(b"-123", type=float)
        assert isinstance(x, float)
        assert x == -123.0

    def test_decode_int_type_error(self):
        with pytest.raises(
            structtype.ValidationError, match="Expected `str`, got `int`"
        ):
            _json_decode(b"123", type=str)


class TestLiteral:
    @pytest.mark.parametrize(
        "values",
        [
            (1, 2, 3),
            ("one", "two", "three"),
            (1, 2, "three", "four"),
            (1, None),
            ("one", None),
            (True,),
            (False,),
            (True, False),
            (True, 1, "yes"),
        ],
    )
    def test_literal(self, values):
        literal = Literal[values]
        dec = JSONDecoder(literal)
        for val in values:
            assert dec.decode(_json_encode(val)) == val

        for bad in ["bad", 1234]:
            with pytest.raises(structtype.ValidationError):
                dec.decode(_json_encode(bad))

    def test_int_literal_errors(self):
        dec = JSONDecoder(Literal[1, 2, 3])

        with pytest.raises(structtype.ValidationError, match="Invalid enum value 4"):
            dec.decode(b"4")

        with pytest.raises(
            structtype.ValidationError, match="Expected `int`, got `str`"
        ):
            dec.decode(b'"bad"')

    def test_str_literal_errors(self):
        dec = JSONDecoder(Literal["one", "two", "three"])

        with pytest.raises(
            structtype.ValidationError, match="Expected `str`, got `int`"
        ):
            dec.decode(b"4")

        with pytest.raises(
            structtype.ValidationError, match="Invalid enum value 'bad'"
        ):
            dec.decode(b'"bad"')

    def test_bool_literal_true_only(self):
        dec = JSONDecoder(Literal[True])
        assert dec.decode(b"true") is True
        with pytest.raises(
            structtype.ValidationError, match="Invalid enum value False"
        ):
            dec.decode(b"false")

    def test_bool_literal_false_only(self):
        dec = JSONDecoder(Literal[False])
        assert dec.decode(b"false") is False
        with pytest.raises(structtype.ValidationError, match="Invalid enum value True"):
            dec.decode(b"true")

    def test_bool_literal_errors(self):
        dec = JSONDecoder(Literal[True])
        with pytest.raises(
            structtype.ValidationError, match="Expected `bool`, got `int`"
        ):
            dec.decode(b"42")
        with pytest.raises(
            structtype.ValidationError, match="Expected `bool`, got `str`"
        ):
            dec.decode(b'"hello"')
        with pytest.raises(
            structtype.ValidationError, match="Expected `bool`, got `null`"
        ):
            dec.decode(b"null")


class TestFloat:
    @pytest.mark.parametrize(
        "x",
        [
            0.1 + 0.2,
            -0.1 - 0.2,
            1.0,
            -1.0,
            sys.float_info.min,
            sys.float_info.max,
            1.0 / 3,
            2.0**-24,
            2.0**-14,
            2.0**-149,
            2.0**-126,
            sys.float_info.min / 2,
            sys.float_info.min / 10,
            sys.float_info.min / 1000,
            sys.float_info.min / 100000,
            5e-324,
            2.9802322387695312e-8,
            2.109808898695963e16,
            4.940656e-318,
            1.18575755e-316,
            2.989102097996e-312,
            9.0608011534336e15,
            4.708356024711512e18,
            9.409340012568248e18,
            1.2345678,
            5.764607523034235e39,
            1.152921504606847e40,
            2.305843009213694e40,
            4.294967294,
            4.294967295,
            4.294967296,
            4.294967297,
            4.294967298,
            1.7800590868057611e-307,
            2.8480945388892175e-306,
            2.446494580089078e-296,
            4.8929891601781557e-296,
            1.8014398509481984e16,
            3.6028797018963964e16,
            2.900835519859558e-216,
            5.801671039719115e-216,
            3.196104012172126e-27,
            9.007199254740991e15,
            9.007199254740992e15,
            3.1462737709539517e18,
        ],
    )
    def test_roundtrip_float_tricky_cases(self, x):
        """Tricky float values, many taken from
        https://github.com/ulfjack/ryu/blob/master/ryu/tests/d2s_test.cc"""
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2

    @pytest.mark.parametrize("x", [-0.0, 0.0])
    def test_roundtrip_signed_zero(self, x):
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2
        assert math.copysign(1.0, x) == math.copysign(1.0, x2)

    @pytest.mark.parametrize("n", range(-15, 15))
    def test_roundtrip_float_powers_10(self, n):
        x = 10.0**n
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2

    @pytest.mark.parametrize("n", range(-15, 14))
    def test_roundtrip_float_lots_of_middle_zeros(self, n):
        x = 1e15 + 10.0**n
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2

    @pytest.mark.parametrize("n", range(1, 17))
    def test_roundtrip_float_integers(self, n):
        x = float("".join(itertools.islice(itertools.cycle("123456789"), n)))
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2

    @pytest.mark.parametrize("scale", [0.0001, 1, 1000])
    @pytest.mark.parametrize("n", range(54))
    def test_roundtrip_float_powers_of_2(self, n, scale):
        x = (2.0**n) * scale
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2

    def test_roundtrip_float_random_checks(self, rand):
        for _ in range(1000):
            x = rand.float()
            s = _json_encode(x)
            x2 = _json_decode(s)
            assert x == x2

    @pytest.mark.parametrize(
        "s",
        [
            str(2**64 - 1).encode(),  # 20 digits, no overflow
            str(2**64).encode(),  # 20 digits, overflow
            str(2**64 + 1).encode(),  # 20 digits, overflow
            str(2**68).encode(),  # 21 digits
        ],
    )
    @pytest.mark.parametrize("i", [-5, 0, 5])
    def test_decode_float_long_mantissa(self, s, i):
        if i > 0:
            s = s[:i] + b"." + s[i:]
        elif i == 0:
            s += b".0"
        else:
            s = b"0." + b"0" * (-i) + s
        x = _json_decode(s)
        x2 = _json_decode(s, type=float)
        assert float(s) == x == x2
        with pytest.raises(
            structtype.ValidationError, match="Expected `int`, got `float`"
        ):
            _json_decode(s, type=int)

    @pytest.mark.parametrize("n", [5, 20, 300, 500])
    def test_decode_float_lots_of_leading_zeros(self, n):
        s = b"0." + b"0" * n + b"123"
        x = _json_decode(s)
        x2 = _json_decode(s, type=float)
        assert x == x2 == float(s)

    @pytest.mark.parametrize("n", [5, 20, 300, 500])
    def test_decode_float_lots_of_middle_leading_zeros(self, n):
        s = b"1." + b"0" * n + b"123"
        x = _json_decode(s)
        x2 = _json_decode(s, type=float)
        assert x == x2 == float(s)

    @pytest.mark.parametrize("prefix", [b"0", b"0.0", b"0.0001", b"123", b"123.000"])
    @pytest.mark.parametrize("e", [b"e", b"E"])
    @pytest.mark.parametrize("sign", [b"+", b"-", b""])
    @pytest.mark.parametrize("exp", [b"0", b"000", b"12", b"300"])
    def test_decode_float_with_exponent(self, prefix, e, sign, exp):
        s = prefix + e + sign + exp
        x = _json_decode(s)
        x2 = _json_decode(s, type=float)
        assert x == x2 == float(s)

    def test_decode_float_long_decimal_large_exponent(self):
        s = b"0." + b"0" * 500 + b"123e500"
        x = _json_decode(s)
        assert x == float(s)

    @pytest.mark.parametrize("s", [b"123e308", b"-123e308", b"123e50000", b"123e50000"])
    def test_decode_float_boundaries_errors(self, s):
        with pytest.raises(structtype.ValidationError, match="Number out of range"):
            _json_decode(s)

    @pytest.mark.parametrize(
        "s",
        [
            "-2.2222222222223e-322",
            "9007199254740993.0",
            "860228122.6654514319E+90",
            "10000000000000000000",
            "10000000000000000000000000000001000000000000",
            "10000000000000000000000000000000000000000001",
            "1.1920928955078125e-07",
            (
                "9355950000000000000.0000000000000000000000000000000000184467440737095516160000"
                "018446744073709551616184467440737095516140737095516161844674407370955161600018"
                "446744073709551616600000184467440737095516161844674407370955161407370955161618"
                "446744073709551616000184467440737095516160184467440737095567445161618446744073"
                "709551614073709551616184467440737095516160001844674407370955161601844674407370"
                "955161161600018446744073709500184467440737095516160018446744073709551616001844"
                "674407370955116816446744073709551616000184407370955161601844674407370955161618"
                "446744073709551616000184467440753691075160161161600018446744073709500184467440"
                "737095516160018446744073709551616001844674407370955161618446744073709551616000"
                "1844955161618446744073709551616000184467440753691075160018446744073709"
            ),
            (
                "2.2250738585072021241887014792022203290724052827943903781430313383743510731924"
                "419468675440643256388185138218821850243806999994773301300564988410779192874134"
                "192929720097048195199306799329096904278406473168204156592672863293363047467012"
                "331685298342215274451726083585965456631928283524478778779989431077978383369915"
                "928859455521371418112845825114558431922307989750439508685941245723089173894616"
                "936837232119137365897797772328669884035639025104444303545739673370658398105542"
                "045669382465841374760715598117657387762674766591238719993190400631733470900301"
                "279018817520344719025002806127777791679839109057858400646471594381051148915428"
                "277504117468219413395246668250343130618158782937900420539237507208336669324158"
                "0002758391118854188641513168478436313080237596295773983001708984375e-308"
            ),
            "1.0000000000000006661338147750939242541790008544921875",
            "1090544144181609348835077142190",
            "2.2250738585072013e-308",
            "-92666518056446206563E3",
            "-92666518056446206563E3",
            "-42823146028335318693e-128",
            "90054602635948575728E72",
            (
                "1.0000000000000018855892087022346387017456602069175351539464355066307055836837"
                "3221972569761144603605635692374830246134201063722058e-309"
            ),
            "0e9999999999999999999999999999",
            "-2402844368454405395.2",
            "2402844368454405395.2",
            "7.0420557077594588669468784357561207962098443483187940792729600000e+59",
            "7.0420557077594588669468784357561207962098443483187940792729600000e+59",
            "-1.7339253062092163730578609458683877051596800000000000000000000000e+42",
            "-2.0972622234386619214559824785284023792871122537545728000000000000e+52",
            "-1.0001803374372191849407179462120053338028379051879898808320000000e+57",
            "-1.8607245283054342363818436991534856973992070520151142825984000000e+58",
            "-1.9189205311132686907264385602245237137907390376574976000000000000e+52",
            "-2.8184483231688951563253238886553506793085187889855201280000000000e+54",
            "-1.7664960224650106892054063261344555646357024359107788800000000000e+53",
            "-2.1470977154320536489471030463761883783915110400000000000000000000e+45",
            "-4.4900312744003159009338275160799498340862630046359789166919680000e+61",
            "1.797693134862315700000000000000001e308",
            "1.00000006e+09",
            "4.9406564584124653e-324",
            "4.9406564584124654e-324",
            "2.2250738585072009e-308",
            "2.2250738585072014e-308",
            "1.7976931348623157e308",
            "1.7976931348623158e308",
            "4503599627370496.5",
            "4503599627475352.5",
            "4503599627475353.5",
            "2251799813685248.25",
            "1125899906842624.125",
            "1125899906842901.875",
            "2251799813685803.75",
            "4503599627370497.5",
            "45035996.273704995",
            "45035996.273704985",
            (
                "0.0000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000445"
                "014771701440227211481959341826395186963909270329129604685221944964444404215389"
                "103305904781627017582829831782607924221374017287738918929105531441481564124348"
                "675997628212653465850710457376274429802596224490290377969811444461457051026631"
                "151003182879495279596682360399864792509657803421416370138126133331198987655154"
                "514403152612538132666529513060001849177663286607555958373922409899478075565940"
                "981010216121988146052587425791790000716759993441450860872056815779154359230189"
                "103349648694206140521828924314457976051636509036065141403772174422625615902446"
                "685257673724464300755133324500796506867194913776884780053099639677097589658441"
                "378944337966219939673169362804570848666132067970177289160800206986794085513437"
                "28867675409720757232455434770912461317493580281734466552734375"
            ),
            (
                "0.0000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000000"
                "000000000000000000000000000000000000000000000000000000000000000000000000000222"
                "507385850720088902458687608585988765042311224095946549352480256244000922823569"
                "517877588880375915526423097809504343120858773871583572918219930202943792242235"
                "598198275012420417889695713117910822610439719796040004548973919380791989360815"
                "256131133761498420432717510336273915497827315941438281362751138386040942494649"
                "422863166954291050802018159266421349966065178030950759130587198464239060686371"
                "020051087232827846788436319445158661350412234790147923695852083215976210663754"
                "016137365830441936037147783553066828345356340050740730401356029680463759185831"
                "631242245215992625464943008368518617194224176464551371354201322170313704965832"
                "101546540680353974179060225895030235019375197730309457631732108525072993050897"
                "61582519159720757232455434770912461317493580281734466552734375"
            ),
            (
                "143845666314139027352611820764223558118322784524633123116263665379036815209139"
                "419693036582863468763794815794077659918279138752713535303473835713411031060945"
                "569390082419354977279201654318268051974058035436546798544018359870131225762454"
                "556233139701832992861319612559027418772007391481806253083031653315809862498411"
                "888929828137181228878953731059903752911341543873895489475212472498306724110876"
                "448834645437669901867307840475112141480493722424080599312381693232622368309077"
                "056159757045779393298582616260425588452913412639628220212652625338938342180672"
                "795458852559611437980126909409632980505480308929973699687095125857301087740440"
                "745195384669860919821392688269207855703322826525930548119852605981316446918758"
                "669325733577952202040764549868426333992190522755661669812996741289128223168550"
                "466067127792719829000982468018631975097866573457668378425580226970891736171946"
                "604317520115884909788137047711185017157986905601606166617302905958843377601564"
                "443970505037755427769614392827809345379280384625271596601673322264644238289212"
                "394005244134682242972159388437821255870100435692424303005951748934664657772462"
                "249891975259738209522250031112418182351225107135618176937657765139002829779615"
                "620881537508915912839494571051586133448626710179749711112590927250519479287088"
                "961717975870344260801614334326215999814970060659779253557445756042922697427344"
                "363032381874773077131676339857211087495998192373246307688452867739265415001026"
                "982223940199342748237651323138921235358357356637691557265091686655361236618737"
                "895955498356671276709337290603018897622016905802535497362221166650454931695827"
                "188097569714354656446980679135870731887307570838334500409015197406832583817753"
                "126695417740666139222980134999469594150993565535565298572378215357008408956013"
                "9142231.7384750423625968754491545523922995489471381620816941686753406778438076"
                "131297804493233637590270129724669873709218168131626587547265451210905455072402"
                "670004565947865409496052607224619378706306348749917293982080264676981318986918"
                "30012167897399682179601734569071423681e-1500"
            ),
            "-2240084132271013504.131248280843119943687942846658579428",
        ],
        ids=itertools.count(),
    )
    def test_decode_float_cases_from_fastfloat(self, s):
        """Some tricky test cases from
        https://github.com/fastfloat/fast_float/blob/main/tests/basictest.cpp"""
        x = _json_decode(s.encode(), type=float)
        assert x == float(s)

    @pytest.mark.parametrize("negative", [True, False])
    def test_decode_long_float_rounds_to_zero(self, negative):
        s = b"0." + b"0" * 400 + b"1"
        if negative:
            s = b"-" + s
        x = _json_decode(s)
        assert x == 0.0
        assert (math.copysign(1.0, x) < 0) == negative

    @pytest.mark.parametrize(
        "s",
        [
            "0." + "0" * 900 + "123451e875",
            "0." + "0" * 900 + "12345" * 40 + "1e875",
            "0." + "0" * 900 + "12345" * 400 + "1e875",
            "1" * 30000 + "e-30000",
        ],
        ids=itertools.count(),
    )
    def test_decode_long_float_truncated_but_exp_brings_back_in_bounds(self, s):
        """The digits part of these would put them over the limit to inf, but
        the exponent bit brings them back in range"""
        x = _json_decode(s.encode())
        assert x == float(s)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"1.", "invalid number"),
            (b"1..", "invalid number"),
            (b"1.2.", "trailing characters"),
            (b".123", "invalid character"),
            (b"001.2", "invalid number"),
            (b"00.2", "invalid number"),
            (b"1a2", "trailing characters"),
            (b"1.e2", "invalid number"),
            (b"1.2e", "invalid number"),
            (b"1.2e+", "invalid number"),
            (b"1.2e-", "invalid number"),
            (b"1.2ea", "invalid number"),
            (b"1.2e1a", "trailing characters"),
            (b"1.2e1-2", "trailing characters"),
            (b"123 456", "trailing characters"),
            (b"123. 456", "invalid number"),
            (b"123.456 e2", "trailing characters"),
            (b"123.456e 2", "invalid number"),
        ],
    )
    def test_decode_float_malformed(self, s, error):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"1" * 25 + b".", "invalid number"),
            (b"1" * 25 + b".2.", "trailing characters"),
            (b"1" * 25 + b".e", "invalid number"),
            (b"1" * 25 + b".e2", "invalid number"),
            (b"1" * 25 + b".2e", "invalid number"),
            (b"1" * 25 + b".2e-", "invalid number"),
            (b"1" * 25 + b".2e+", "invalid number"),
            (b"1" * 25 + b".2ea", "invalid number"),
        ],
        ids=itertools.count(),
    )
    def test_decode_long_float_malformed(self, s, error):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s)

    @pytest.mark.parametrize(
        "s",
        [
            b"1e500",
            b"-1e500",
            b"123456789e301",
            b"-123456789e301",
            b"0.01e311",
            b"-0.01e311",
            b"1" * 3000 + b"e-2600",
            b"-" + b"1" * 3000 + b"e-2600",
        ],
        ids=itertools.count(),
    )
    def test_decode_float_out_of_bounds(self, s):
        with pytest.raises(structtype.ValidationError, match="out of range"):
            _json_decode(s)

    @pytest.mark.parametrize("s", [b"1.23e3", b"1.2", b"1e2"])
    def test_decode_float_err_expected_int(self, s):
        with pytest.raises(
            structtype.ValidationError, match="Expected `int`, got `float`"
        ):
            _json_decode(s, type=int)

class TestDecimal:
    """Most decimal tests are in test_common.py, the ones here are for json
    specific behaviors"""

    def test_decimal_to_number_keeps_precision(self):
        enc = JSONEncoder(decimal_as_number=True)
        msg = enc.encode(Decimal("1.3000"))
        assert msg == b"1.3000"

    @pytest.mark.parametrize("as_number", [False, True])
    def test_decimal_dict_keys_encoded_as_strings(self, as_number):
        """JSON object keys must be strings, whatever decimal_as_number says
        about values."""
        enc = JSONEncoder(decimal_as_number=as_number)
        msg = enc.encode({Decimal("1.5"): 1})
        assert msg == b'{"1.5":1}'
        assert _json_decode(msg, type=dict[Decimal, int]) == {Decimal("1.5"): 1}

    @pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
    def test_decimal_non_finite_as_number_is_null(self, value):
        enc = JSONEncoder(decimal_as_number=True)
        assert enc.encode(Decimal(value)) == b"null"

    def test_decimal_non_finite_as_string_unchanged(self):
        assert JSONEncoder().encode(Decimal("NaN")) == b'"NaN"'

    @pytest.mark.parametrize(
        "msg",
        [
            "123",
            "-123",
            "1e3",
            "-1e3",
            "1.0100",
            "-1.0100",
            "0.123456789123456789123456789",
            "-0.123456789123456789123456789",
            "123456789123456789123456789",
            "-123456789123456789123456789",
        ],
    )
    def test_decimal_from_number_keeps_precision(self, msg):
        res = _json_decode(msg, type=Decimal)
        sol = Decimal(msg)
        assert res == sol
        assert str(res) == str(sol)  # check trailing 0s

    @pytest.mark.parametrize(
        "msg",
        [
            "123_",
            "123_45",
            "123._",
            "123.",
            "123.45_",
            "123.45_6",
            "123456789123456789123456789_",
            "123456789123456789123456789.",
            "0.123456789123456789123456789_",
        ],
    )
    def test_decimal_from_number_still_errors_on_invalid_number(self, msg):
        """Check that decimal strings that `decimal.Decimal` will happily parse
        but aren't valid JSON still error as invalid JSON"""
        Decimal(msg)
        with pytest.raises(structtype.ValidationError) as rec:
            _json_decode(msg)

        # exact type, not a schema-validation subclass
        assert type(rec.value) is structtype.ValidationError
        assert "JSON is malformed" in str(rec.value)

    def test_decimal_from_number_priority(self):
        posint = "123"
        negint = "-123"
        bigint = "123456789" * 3
        double = "123.45"
        extdouble = "123." + ("123456789" * 3)

        cases = [
            (posint, Decimal, Decimal),
            (negint, Decimal, Decimal),
            (bigint, Decimal, Decimal),
            (double, Decimal, Decimal),
            (extdouble, Decimal, Decimal),
            (posint, Decimal | int, int),
            (negint, Decimal | int, int),
            (bigint, Decimal | int, int),
            (double, Decimal | int, Decimal),
            (extdouble, Decimal | int, Decimal),
            (posint, Decimal | float, float),
            (negint, Decimal | float, float),
            (bigint, Decimal | float, float),
            (double, Decimal | float, float),
            (extdouble, Decimal | float, float),
            (posint, Decimal | int | float, int),
            (negint, Decimal | int | float, int),
            (bigint, Decimal | int | float, int),
            (double, Decimal | int | float, float),
            (extdouble, Decimal | int | float, float),
        ]

        for msg, request_type, out_type in cases:
            out = _json_decode(msg, type=request_type)
            assert type(out) is out_type


class TestSequences:
    @pytest.mark.parametrize("x", [[], [1], [1, "two", False]])
    @pytest.mark.parametrize("type", [list, set, frozenset, tuple])
    def test_roundtrip_sequence(self, x, type):
        x = type(x)
        s = _json_encode(x)
        x2 = _json_decode(s, type=type)
        assert x == x2
        assert isinstance(x2, type)

    @pytest.mark.parametrize(
        "s, x",
        [
            (b"[\t\n\r ]", []),
            (b"[\t\n 1\r ]", [1]),
            (b"[ 1\n ,\t  2\r  ]", [1, 2]),
            (b" \t [\n 1 ,  2 \t ]\r  ", [1, 2]),
        ],
    )
    @pytest.mark.parametrize("type", [list, set, frozenset, tuple])
    def test_decode_sequence_ignores_whitespace(self, s, x, type):
        x2 = _json_decode(s, type=type)
        assert isinstance(x2, type)
        assert type(x) == type(x2)

    def test_decode_typed_list(self):
        dec = JSONDecoder(list[int])
        assert dec.decode(b"[]") == []
        assert dec.decode(b"[1]") == [1]
        assert dec.decode(b"[1,2]") == [1, 2]

    def test_decode_typed_set(self):
        dec = JSONDecoder(set[int])
        assert dec.decode(b"[]") == set()
        assert dec.decode(b"[1]") == {1}
        assert dec.decode(b"[1,2]") == {1, 2}

    def test_decode_typed_frozenset(self):
        dec = JSONDecoder(frozenset[int])
        assert dec.decode(b"[]") == frozenset()
        assert dec.decode(b"[1]") == frozenset({1})
        assert dec.decode(b"[1,2]") == frozenset({1, 2})

    @pytest.mark.parametrize("type", [set, frozenset, set[list[int]]])
    def test_decode_unhashable_item(self, type):
        """Arrays decode as lists, which can't be added to a set. This must
        raise a ValidationError, not a bare TypeError."""
        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected a hashable value, got `list` - at `\$\[0\]`",
        ):
            _json_decode(b"[[1, 2]]", type=type)

    def test_decode_unhashable_item_nested_path(self):
        class Ex(Struct):
            values: set

        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected a hashable value, got `dict` - at `\$\.values\[0\]`",
        ):
            Ex.struct_validate_json(b'{"values": [{"a": 1}]}')

    def test_decode_typed_vartuple(self):
        dec = JSONDecoder(tuple[int, ...])
        assert dec.decode(b"[]") == ()
        assert dec.decode(b"[1]") == (1,)
        assert dec.decode(b"[1,2]") == (
            1,
            2,
        )

    @pytest.mark.parametrize("type", [list[int], set[int], tuple[int, ...]])
    @pytest.mark.parametrize("bad_index", [0, 9, 10, 91, 1234])
    def test_decode_typed_list_wrong_element_type(self, type, bad_index):
        dec = JSONDecoder(type)
        data = [1] * (bad_index + 1)
        data[bad_index] = "oops"
        msg = _json_encode(data)
        err_msg = rf"Expected `int`, got `str` - at `\$\[{bad_index}\]`"
        with pytest.raises(structtype.ValidationError, match=err_msg):
            dec.decode(msg)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"[", "truncated"),
            (b"[1", "truncated"),
            (b"[,]", "invalid character"),
            (b"[, 1]", "invalid character"),
            (b"[1, ]", "trailing comma in array"),
            (b"[1, 2 3]", r"expected ',' or ']'"),
        ],
    )
    @pytest.mark.parametrize("type", [list, set, tuple, tuple[int, int, int]])
    def test_decode_sequence_malformed(self, s, error, type):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=type)

    def test_decode_fixtuple_any(self):
        dec = JSONDecoder(tuple[Any, Any, Any])
        x = (1, "two", False)
        res = dec.decode(b'[1, "two", false]')
        assert res == x
        with pytest.raises(
            structtype.ValidationError, match="Expected `array`, got `int`"
        ):
            dec.decode(b"1")
        with pytest.raises(
            structtype.ValidationError, match="Expected `array` of length 3"
        ):
            dec.decode(b'[1, "two"]')

    def test_decode_fixtuple_typed(self):
        dec = JSONDecoder(tuple[int, str, bool])
        x = (1, "two", False)
        res = dec.decode(b'[1, "two", false]')
        assert res == x
        with pytest.raises(structtype.ValidationError, match="Expected `bool`"):
            dec.decode(b'[1, "two", "three"]')
        with pytest.raises(
            structtype.ValidationError, match="Expected `array` of length 3"
        ):
            dec.decode(b'[1, "two"]')


class TestNamedTuple:
    """Most tests are in `test_common`, this just tests some JSON peculiarities"""

    @pytest.mark.parametrize(
        "s, x",
        [(b"[\t\n\r ]", ()), (b"   [  1  ,  2  ]   ", (1, 2))],
    )
    def test_decode_namedtuple_ignores_whitespace(self, s, x):
        class Test(NamedTuple):
            a: int = 0
            b: int = 1

        x2 = _json_decode(s, type=Test)
        assert x2 == Test(*x)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"[", "truncated"),
            (b"[1", "truncated"),
            (b"[,]", "invalid character"),
            (b"[, 1]", "invalid character"),
            (b"[1, ]", "trailing comma in array"),
            (b"[1, 2 3]", r"expected ',' or ']'"),
        ],
    )
    def test_decode_namedtuple_malformed(self, s, error):
        class Test(NamedTuple):
            a: int
            b: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test)

    def test_namedtuple_like(self):
        # These are not real NamedTuples, but previously passed the structural
        # check used by the decoder. Invalid metadata must be treated as a
        # custom type instead of crashing.
        class FieldsNotTuple(tuple):
            _fields = ["a", "b"]
            _field_defaults = {}

        class NotSequenceFields(tuple):
            _fields = 1

        class MissingFields(tuple):
            pass

        class MissingDefaults(tuple):
            _fields = ("a", "b")

        class DefaultsNotDict(tuple):
            _fields = ("a", "b")
            _field_defaults = []

        class NotTupleSubclass:
            _fields = ("a", "b")
            _field_defaults = {}

        for klass in (
            FieldsNotTuple,
            NotSequenceFields,
            MissingFields,
            MissingDefaults,
            DefaultsNotDict,
            NotTupleSubclass,
        ):
            with pytest.raises(structtype.ValidationError, match=klass.__name__):
                _json_decode(b"[1, 2]", type=klass)


def test_dump_does_not_probe_instance_dataclass_fields():
    calls = []

    class Weird:
        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class Ex(Struct):
        x: Weird

    with pytest.raises(structtype.SerializationError, match="unsupported"):
        Ex(Weird()).struct_dump_json()
    assert "__dataclass_fields__" not in calls


class TestDict:
    def test_encode_dict_raises_non_string_or_numeric_keys(self):
        with pytest.raises(structtype.SerializationError):
            _json_encode({"a": 1, (1, 2): "bad"})

    @pytest.mark.parametrize("x", [{}, {"a": 1}, {"a": 1, "b": 2}])
    def test_roundtrip_dict(self, x):
        s = _json_encode(x)
        x2 = _json_decode(s)
        assert x == x2
        assert json.loads(s) == x

    def test_decode_any_dict(self):
        x = _json_decode(b'{"a": 1, "b": "two", "c": false}')
        assert x == {"a": 1, "b": "two", "c": False}

    @pytest.mark.parametrize(
        "s, x",
        [
            (b"{\t\n\r }", {}),
            (b'{\t\n\r "a"    :     1}', {"a": 1}),
            (b'{ "a"\t : 1 \n, "b": \r 2  }', {"a": 1, "b": 2}),
            (b'   { "a"\t : 1 \n, "b": \r 2  }   ', {"a": 1, "b": 2}),
        ],
    )
    def test_decode_dict_ignores_whitespace(self, s, x):
        x2 = _json_decode(s)
        assert x == x2

    def test_decode_dict_wrong_element_type(self):
        dec = JSONDecoder(dict[str, int])
        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `int`, got `str` - at `\$\['a'\]`",
        ):
            dec.decode(b'{"a": "bad"}')

    def test_decode_dict_literal_key(self):
        dec = JSONDecoder(dict[Literal["a", "b"], int])
        assert dec.decode(b'{"a": 1, "b": 2}') == {"a": 1, "b": 2}

        with pytest.raises(structtype.ValidationError, match="Invalid enum value 'c'"):
            dec.decode(b'{"a": 1, "c": 2}')

    def test_decode_dict_enum_key(self):
        dec = JSONDecoder(dict[FruitStr, int])
        assert dec.decode(b'{"apple": 1, "banana": 2}') == {
            FruitStr.APPLE: 1,
            FruitStr.BANANA: 2,
        }

        with pytest.raises(
            structtype.ValidationError, match="Invalid enum value 'carrot'"
        ):
            dec.decode(b'{"apple": 1, "carrot": 2}')

    def test_decode_dict_str_key_constraints(self):
        dec = JSONDecoder(dict[Annotated[str, structtype.StrConstraint(min_length=3)], int])
        assert dec.decode(b'{"abc": 1, "def": 2}') == {"abc": 1, "def": 2}

        with pytest.raises(
            structtype.ValidationError, match="Expected `str` of length >= 3"
        ):
            dec.decode(b'{"a": 1}')

    @pytest.mark.parametrize(
        "key",
        [
            1,
            1.5,
            FruitInt.APPLE,
            FruitStr.APPLE,
            uuid.uuid4(),
            datetime.datetime.now(),
            datetime.date.today(),
            datetime.datetime.now().time(),
            datetime.timedelta(1.5),
            b"test",
            Decimal("1.5"),
        ],
    )
    def test_roundtrip_dict_key_types(self, key):
        msg = {key: 100}
        from structtype._core import _dump

        sol = _json_encode(_dump(msg, str_keys=True))
        res = _json_encode(msg)
        assert res == sol

        msg2 = _json_decode(sol, type=dict[type(key), int])
        assert msg == msg2

    def test_encode_dict_plain_enum_str_key(self):
        # Regression: a plain `enum.Enum` with str values, used as a dict key.
        # json.encode previously raised "Only dicts with str-like or
        # number-like keys are supported", even though `dict[FruitStr, int]` is
        # an accepted decode type and both msgpack and dump handle it.
        msg = {FruitStr.APPLE: 1, FruitStr.BANANA: 2}

        res = _json_encode(msg)
        assert res == b'{"apple":1,"banana":2}'

        expected = {"apple": 1, "banana": 2}
        from structtype._core import _dump

        assert _dump(msg) == expected

        # Full round-trip through the accepted decode type.
        assert _json_decode(res, type=dict[FruitStr, int]) == msg

    def test_encode_dict_plain_enum_str_key_nested(self):
        # The same must hold when the dict is nested inside a Struct field.
        class Rec(structtype.Struct):
            fruits: dict[FruitStr, int]

        rec = Rec(fruits={FruitStr.APPLE: 5})
        res = _json_encode(rec)
        assert res == b'{"fruits":{"apple":5}}'
        assert _json_decode(res, type=Rec) == rec

    def test_encode_dict_plain_int_enum_key(self):
        # A plain Enum with int values (not IntEnum) must keep round-tripping.
        class IntVals(enum.Enum):
            A = 1
            B = 2

        msg = {IntVals.A: 9, IntVals.B: 8}
        res = _json_encode(msg)
        assert res == b'{"1":9,"2":8}'
        assert _json_decode(res, type=dict[IntVals, int]) == msg

    def test_decode_dict_int_enum_key(self):
        dec = JSONDecoder(dict[FruitInt, int])
        assert dec.decode(b'{"-1": 10, "2": 20}') == {
            FruitInt.APPLE: 10,
            FruitInt.BANANA: 20,
        }

        with pytest.raises(structtype.ValidationError, match="Invalid enum value 3"):
            dec.decode(b'{"-1": 1, "3": 2}')

    @pytest.mark.parametrize("x", [-(2**63), 2**64 - 1])
    def test_encode_dict_int_key(self, x):
        msg = {-(2**63): "a", 0: "b", 2**64 - 1: "c"}
        s = _json_encode(msg)
        assert s == b'{"-9223372036854775808":"a","0":"b","18446744073709551615":"c"}'

        for x in [-(2**63) - 1, 2**64]:
            s = _json_encode({x: "a"})
            assert s == f'{{"{x}":"a"}}'.encode()

    def test_decode_dict_int_key(self):
        msg = {-(2**63): "a", 0: "b", 2**64 - 1: "c"}
        buf = _json_encode(msg)
        res = _json_decode(buf, type=dict[int, str])
        assert res == msg

    @pytest.mark.parametrize("s", ['""', '"-"', '"a"', '"-a"', '"01"', '"1a"'])
    def test_decode_dict_int_key_malformed(self, s):
        bad = ("{%s: 1}" % s).encode("utf-8")
        with pytest.raises(
            structtype.ValidationError, match="Expected `int`, got `str`"
        ):
            _json_decode(bad, type=dict[int, int])

    @pytest.mark.parametrize("x", [-(2**63) - 1, 2**64, 2**65])
    def test_decode_dict_big_int(self, x):
        msg = {str(x): 1}
        buf = _json_encode(msg)
        res = _json_decode(buf, type=dict[int, int])
        assert res == {x: 1}
        assert type(list(res)[0]) is int

    def test_decode_dict_int_key_constraints(self):
        dec = JSONDecoder(dict[Annotated[int, structtype.NumericConstraint(ge=3)], int])
        assert dec.decode(b'{"4": 1, "5": 2}') == {4: 1, 5: 2}

        with pytest.raises(structtype.ValidationError, match="Expected `int` >= 3"):
            dec.decode(b'{"2": 1}')

    def test_decode_dict_int_literal_key(self):
        dec = JSONDecoder(dict[Literal[-1, 2], int])
        assert dec.decode(b'{"-1": 10, "2": 20}') == {-1: 10, 2: 20}

        with pytest.raises(structtype.ValidationError, match="Invalid enum value 3"):
            dec.decode(b'{"-1": 10, "3": 20}')

    def test_encode_dict_float_key(self):
        msg = {
            1.5: 1,
            -1.5: 2,
            0.0: 3,
            float("-inf"): 4,
            float("inf"): 5,
            float("nan"): 6,
        }
        sol = _json_encode({str(k): v for k, v in msg.items()})
        res = _json_encode(msg)
        assert res == sol

    def test_decode_dict_float_key(self):
        msg = {"1.5": 1, "inf": 2, "-inf": 3, "0": 4, "-1.5e12": 5, "123": 6}
        buf = _json_encode(msg)
        sol = {float(k): v for k, v in msg.items()}
        res = _json_decode(buf, type=dict[float, int])
        assert res == sol

    def test_decode_dict_int_or_float_key(self):
        buf = b'{"1.5": "a", "123": "b"}'
        sol = {1.5: "a", 123: "b"}
        res = _json_decode(buf, type=dict[int | float, str])
        assert res == sol
        assert type(list(res.keys())[-1]) is int

    def test_encode_dict_str_subclass_key(self):
        class mystr(str):
            pass

        msg = _json_encode({mystr("test"): 1})
        assert msg == b'{"test":1}'

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"a"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"a": 1, }', "trailing comma in object"),
            (b'{"a": 1, "b" 2}', "expected ':'"),
            (b'{"a": 1, "b": 2  "c"}', r"expected ',' or '}'"),
        ],
    )
    @pytest.mark.parametrize("type", [dict, Any])
    def test_decode_dict_malformed(self, s, error, type):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=type)

    def test_encode_dict_order_escape(self):
        msg = {"test\nkey": 1, "another\t\rkey": 2}
        res = _json_encode(msg, sort_keys=True)
        sol = b'{"another\\t\\rkey":2,"test\\nkey":1}'
        assert res == sol


class TestTypedDict:
    """Most tests are in `test_common`, this just tests some JSON peculiarities"""

    @pytest.mark.parametrize(
        "s, x",
        [
            (b"{\t\n\r }", {}),
            (b'{\t\n\r "a"    :     1}', {"a": 1}),
            (b'{ "a"\t : 1 \n, "b": \r 2  }', {"a": 1, "b": 2}),
            (b'   { "a"\t : 1 \n, "b": \r 2  }   ', {"a": 1, "b": 2}),
        ],
    )
    def test_decode_typeddict_ignores_whitespace(self, s, x):
        class Test(TypedDict, total=False):
            a: int
            b: int

        x2 = _json_decode(s, type=Test)
        assert x == x2

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"a"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"a": 1, }', "trailing comma in object"),
            (b'{"a": 1, "b" 2}', "expected ':'"),
            (b'{"a": 1, "b": 2  "c"}', r"expected ',' or '}'"),
        ],
    )
    def test_decode_typeddict_malformed(self, s, error):
        class Test(TypedDict, total=False):
            a: int
            b: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test)


class TestDataclass:
    """Most tests are in `test_common`, this just tests some JSON peculiarities"""

    @pytest.mark.parametrize(
        "s, x",
        [
            (b"{\t\n\r }", {}),
            (b'{\t\n\r "a"    :     1}', {"a": 1}),
            (b'{ "a"\t : 1 \n, "b": \r 2  }', {"a": 1, "b": 2}),
            (b'   { "a"\t : 1 \n, "b": \r 2  }   ', {"a": 1, "b": 2}),
        ],
    )
    def test_decode_dataclass_ignores_whitespace(self, s, x):
        @dataclass
        class Test:
            a: int = -1
            b: int = -2

        x2 = _json_decode(s, type=Test)
        assert x2 == Test(**x)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"a"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"a": 1, }', "trailing comma in object"),
            (b'{"a": 1, "b" 2}', "expected ':'"),
            (b'{"a": 1, "b": 2  "c"}', r"expected ',' or '}'"),
        ],
    )
    def test_decode_typeddict_malformed(self, s, error):
        @dataclass
        class Test:
            a: int
            b: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test)

    def test_encode_non_dict_dataclass_fields(self):
        class Weird:
            __dataclass_fields__ = []

        class Ex(Struct):
            x: Weird

        with pytest.raises(RuntimeError, match="is not a dict"):
            _json_encode(Ex(Weird()))

    def test_encode_dataclass_dict_key_eq_error(self):
        class Key:
            def __hash__(self):
                return hash("x")  # matches the field name

            def __eq__(self, other):
                raise RuntimeError("eq failed")

        @dataclass
        class Ex:
            x: int

        obj = Ex(1)
        obj.__dict__ = {Key(): 2}

        with pytest.raises(RuntimeError, match="eq failed"):
            _json_encode(obj)
        with pytest.raises(RuntimeError, match="eq failed"):
            structtype.StructAdapter(Ex).struct_dump(obj)


class TestNonAsciiFieldNames:
    """Field names whose UTF-8 cache has not been materialized (audit §2.1)."""

    def test_typeddict_nonascii_field_name_decodes_json(self):
        key = unmaterialized_str("fïeld")
        TD = TypedDict("TD", {key: int})
        assert _json_decode(b'{"f\xc3\xafeld": 1}', type=TD) == {key: 1}

    def test_typeddict_nonascii_field_name_empty_key_does_not_match(self):
        key = unmaterialized_str("fïeld")
        TD = TypedDict("TD", {key: int})
        with pytest.raises(
            structtype.ValidationError, match="missing required field"
        ):
            _json_decode(b'{"": 1}', type=TD)

    def test_typeddict_nonascii_optional_field_empty_key_is_ignored(self):
        key = unmaterialized_str("fïeld")
        TD = TypedDict("TD", {key: int}, total=False)
        assert _json_decode(b'{"": 1}', type=TD) == {}

    def test_typeddict_nonascii_field_name_struct_validate(self):
        key = unmaterialized_str("fïeld")
        other = unmaterialized_str("fïeld")  # equal, distinct object
        TD = TypedDict("TD", {key: int})
        assert structtype.StructAdapter(TD).struct_validate({other: 1}) == {
            key: 1
        }

    def test_dataclass_nonascii_field_name_decodes_json(self):
        key = unmaterialized_str("wörld")
        D = dataclasses.make_dataclass("D", [(key, int)])
        out = _json_decode(b'{"w\xc3\xb6rld": 1}', type=D)
        assert getattr(out, key) == 1

    def test_dataclass_nonascii_field_name_empty_key_raises(self):
        key = unmaterialized_str("wörld")
        D = dataclasses.make_dataclass("D", [(key, int)])
        with pytest.raises(
            structtype.ValidationError, match="missing required field"
        ):
            _json_decode(b'{"": 1}', type=D)


class TestStruct:
    def test_decode_struct_broken_annotations(self):
        class BrokenAnnotations(Struct):
            x: int

        BrokenAnnotations.__annotations__ = {}

        with pytest.raises(TypeError, match="__annotations__"):
            _json_decode(b'{"x": 1}', type=BrokenAnnotations)

    def test_dump_sorted_dict_key_hash_error(self):
        class Key:
            calls = 0

            def __hash__(self):
                Key.calls += 1
                if Key.calls > 2:
                    raise RuntimeError("hash failed")
                return 42

            def __eq__(self, other):
                return self is other

        class Ex(Struct):
            x: dict[Any, int]

        # `builtin_types` keeps the user key in the dumped dict, so
        # `sort_dict_inplace` re-hashes it.
        with pytest.raises(RuntimeError, match="hash failed"):
            Ex({Key(): 1}).struct_dump(sort_keys=True, builtin_types=[Key])

    def test_decoder_unhashable_origin(self):
        class Origin:
            def __hash__(self):
                raise RuntimeError("hash failed")

        class Ex:
            __origin__ = Origin()
            __args__ = ()

        with pytest.raises(TypeError, match="not supported"):
            JSONDecoder(Ex())

    @pytest.mark.parametrize("tag", [False, "Test", 123])
    def test_encode_empty_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)

        s = _json_encode(Test())
        if tag:
            expected = _json_encode({"type": tag})
            assert s == expected
        else:
            assert s == b"{}"

    @pytest.mark.parametrize("tag", [False, "Test", 123])
    def test_encode_one_field_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)
            a: int

        s = _json_encode(Test(a=1))
        if tag:
            expected = _json_encode({"type": tag, "a": 1})
            assert s == expected
        else:
            assert s == b'{"a":1}'

    @pytest.mark.parametrize("tag", [False, "Test", 123])
    def test_encode_two_field_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)
            a: int
            b: str

        s = _json_encode(Test(a=1, b="two"))
        if tag:
            expected = _json_encode({"type": tag, "a": 1, "b": "two"})
            assert s == expected
        else:
            assert s == b'{"a":1,"b":"two"}'

    def test_decode_struct(self):
        dec = JSONDecoder(Person)
        msg = b'{"first": "harry", "last": "potter", "age": 13, "prefect": false}'
        x = dec.decode(msg)
        assert x == Person("harry", "potter", 13, False)

        # one for struct, one for output of getattr, and one for getrefcount
        assert sys.getrefcount(x.first) <= 3

        with pytest.raises(
            structtype.ValidationError, match="Expected `object`, got `int`"
        ):
            dec.decode(b"1")

    def test_decode_struct_field_wrong_type(self):
        dec = JSONDecoder(Person)

        msg = b'{"first": "harry", "last": "potter", "age": "bad"}'
        with pytest.raises(
            structtype.ValidationError, match=r"Expected `int`, got `str` - at `\$.age`"
        ):
            dec.decode(msg)

    def test_decode_struct_missing_fields(self):
        bad = b'{"first": "harry", "last": "potter"}'
        with pytest.raises(
            structtype.ValidationError, match="Object missing required field `age`"
        ):
            _json_decode(bad, type=Person)

        bad = b"{}"
        with pytest.raises(
            structtype.ValidationError, match="Object missing required field `first`"
        ):
            _json_decode(bad, type=Person)

        bad = b'[{"first": "harry", "last": "potter"}]'
        with pytest.raises(
            structtype.ValidationError,
            match=r"Object missing required field `age` - at `\$\[0\]`",
        ):
            _json_decode(bad, type=list[Person])

    def test_decode_struct_fields_mixed_order(self):
        class Test(structtype.Struct):
            a: int
            b: int
            c: int
            d: int

        sol = Test(0, 1, 2, 3)

        dec = JSONDecoder(Test)

        pairs = list(zip("abcdef", range(6)))

        for data in itertools.permutations(pairs):
            msg = _json_encode(dict(data))
            res = dec.decode(msg)
            assert res == sol

    @pytest.mark.parametrize(
        "extra",
        [
            None,
            False,
            True,
            1,
            2.0,
            "three",
            [1, 2],
            {"a": 1},
        ],
    )
    def test_decode_struct_ignore_extra_fields(self, extra):
        dec = JSONDecoder(Person)

        a = _json_encode(
            {
                "extra1": extra,
                "first": "harry",
                "extra2": extra,
                "last": "potter",
                "age": 13,
                "extra3": extra,
            }
        )
        res = dec.decode(a)
        assert res == Person("harry", "potter", 13)

    def test_decode_struct_defaults_missing_fields(self):
        dec = JSONDecoder(Person)

        a = b'{"first": "harry", "last": "potter", "age": 13}'
        res = dec.decode(a)
        assert res == Person("harry", "potter", 13)
        assert res.prefect is False

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"first"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"age": 13, }', "trailing comma in object"),
            (b'{"age": 13, "first" "harry"}', "expected ':'"),
            (b'{"age": 13, "first": "harry"  "c"}', r"expected ',' or '}'"),
        ],
    )
    def test_decode_struct_malformed(self, s, error):
        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Person)

    @pytest.mark.parametrize("array_like", [False, True])
    def test_struct_gc_maybe_untracked_on_decode(self, array_like):
        class Test(structtype.Struct):
            struct_config = StructConfig(array_like=array_like)
            x: Any
            y: Any
            z: tuple = ()

        enc = JSONEncoder()
        dec = JSONDecoder(list[Test])

        ts = [
            Test(1, 2),
            Test(3, "hello"),
            Test([], []),
            Test({}, {}),
            Test(None, None, ()),
        ]
        a, b, c, d, e = dec.decode(enc.encode(ts))
        assert not gc.is_tracked(a)
        assert not gc.is_tracked(b)
        assert gc.is_tracked(c)
        assert gc.is_tracked(d)
        assert not gc.is_tracked(e)

    def test_struct_recursive_definition(self):
        enc = JSONEncoder()
        dec = JSONDecoder(Node)

        x = Node(Node(Node(), Node(Node())))
        s = enc.encode(x)
        res = dec.decode(s)
        assert res == x

    @pytest.mark.parametrize("tag", ["Test", 0, 2**63 - 1, -(2**63)])
    def test_decode_tagged_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)
            a: int
            b: int

        dec = JSONDecoder(Test)

        # Test decode with and without tag
        for msg in [
            {"a": 1, "b": 2},
            {"type": tag, "a": 1, "b": 2},
            {"a": 1, "type": tag, "b": 2},
        ]:
            res = dec.decode(_json_encode(msg))
            assert res == Test(1, 2)

        # Tag incorrect type
        for bad in [False, 123.456]:
            with pytest.raises(structtype.ValidationError) as rec:
                dec.decode(_json_encode({"type": bad}))
            assert f"Expected `{type(tag).__name__}`" in str(rec.value)
            assert "`$.type`" in str(rec.value)

        # Tag incorrect value
        bad = -3 if isinstance(tag, int) else "bad"
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode({"type": bad}))
        assert f"Invalid value {bad!r}" in str(rec.value)
        assert "`$.type`" in str(rec.value)

    @pytest.mark.parametrize("tag", ["Test", 123, -123])
    def test_decode_tagged_empty_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)

        dec = JSONDecoder(Test)

        # Tag missing
        res = dec.decode(_json_encode({}))
        assert res == Test()

        # Tag present
        res = dec.decode(_json_encode({"type": tag}))
        assert res == Test()

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"type"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"type": "Test1", }', "trailing comma in object"),
            (b'{"type": "Test1", "a" 1}', "expected ':'"),
            (b'{"type": "Test1", "a": 1 "b"}', r"expected ',' or '}'"),
            (b'{"type": nulp}', r"invalid character"),
            (b'{"type": "nulp}', r"truncated"),
            (b'{"a": 1, }', "trailing comma in object"),
            (b'{"a": 1, "b" 1}', "expected ':'"),
            (b'{"a": 1 "b"}', r"expected ',' or '}'"),
        ],
    )
    def test_decode_struct_tag_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=True)
            a: int
            b: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1)

    @pytest.mark.parametrize("ndigits", range(19))
    @pytest.mark.parametrize("negative", [False, True])
    def test_decode_tagged_struct_int_tag(self, ndigits, negative):
        if ndigits == 0:
            s = b"0"
        else:
            s = "".join(
                itertools.islice(itertools.cycle("123456789"), ndigits)
            ).encode()

        tag = int(s)
        if negative:
            tag = -tag

        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag)
            x: int

        t = Test(1)
        msg = _json_encode(t)
        assert _json_decode(msg, type=Test) == t

    def test_decode_tagged_struct_int_tag_uint64_always_invalid(self):
        """Uint64 values aren't currently valid tag values, but we still want
        to raise a good error message."""

        class Test(structtype.Struct):
            struct_config = StructConfig(tag=123)

        with pytest.raises(structtype.ValidationError) as rec:
            _json_decode(_json_encode({"type": 2**64 - 1}), type=Test)
        assert f"Invalid value {2**64 - 1}" in str(rec.value)
        assert "`$.type`" in str(rec.value)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b'{"type": 00}', "invalid number"),
            (b'{"type": -n123}', "invalid character"),
            (b'{"type": 123n}', "expected ',' or '}'"),
            (b'{"type": 123.}', "invalid number"),
            (b'{"type": 123.n}', "invalid number"),
            (b'{"type": 123e}', "invalid number"),
            (b'{"type": 123en}', "invalid number"),
            (b'{"type": 123, }', "trailing comma in object"),
            (b'{"type": 123, "a" 1}', "expected ':'"),
            (b'{"type": 123, "a": 1 "b"}', "expected ',' or '}'"),
            (b'{"type": nulp}', "invalid character"),
            (b'{"type": "bad}', "truncated"),
            (b'{"type": bad}', "invalid character"),
        ],
    )
    def test_decode_struct_int_tag_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=123)
            a: int
            b: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1)


class TestStructUnion:
    """Most functionality is tested in `test_common.py:TestStructUnion`, this only
    checks for malformed inputs and whitespace handling"""

    def test_validate_tag_lookup_eq_error(self):
        class A(Struct):
            struct_config = StructConfig(tag="a")
            a: int

        class B(Struct):
            struct_config = StructConfig(tag="b")
            b: int

        class Key:
            def __hash__(self):
                return hash("type")

            def __eq__(self, other):
                raise RuntimeError("eq failed")

        with pytest.raises(RuntimeError, match="eq failed"):
            structtype.StructAdapter(A | B).struct_validate({Key(): 1})

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"{", "truncated"),
            (b'{"type"', "truncated"),
            (b"{,}", "object keys must be strings"),
            (b"{:}", "object keys must be strings"),
            (b"{1: 2}", "object keys must be strings"),
            (b'{"type": "Test1", }', "trailing comma in object"),
            (b'{"type": "Test1", "a" 1}', "expected ':'"),
            (b'{"type": "Test1", "a": 1 "b"}', r"expected ',' or '}'"),
            (b'{"type": nulp}', r"invalid character"),
            (b'{"a": 1, }', "trailing comma in object"),
            (b'{"a": 1, "b" 1}', "expected ':'"),
            (b'{"a": 1 "b"}', r"expected ',' or '}'"),
        ],
    )
    def test_decode_struct_union_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=True)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=True)

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1 | Test2)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b'{"type": 00}', "invalid number"),
            (b'{"type": -n123}', "invalid character"),
            (b'{"type": 123n}', "expected ',' or '}'"),
            (b'{"type": 123.}', "invalid number"),
            (b'{"type": 123.n}', "invalid number"),
            (b'{"type": 123e}', "invalid number"),
            (b'{"type": 123en}', "invalid number"),
            (b'{"type": 123, }', "trailing comma in object"),
            (b'{"type": 123, "a" 1}', "expected ':'"),
            (b'{"type": 123, "a": 1 "b"}', "expected ',' or '}'"),
            (b'{"type": nulp}', "invalid character"),
            (b'{"type": "bad}', "truncated"),
            (b'{"type": bad}', "invalid character"),
        ],
    )
    def test_decode_struct_union_int_tag_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=-123)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=123)

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1 | Test2)

    @pytest.mark.parametrize(
        "s",
        [
            b'  {  "type"  :  "Test1"  ,  "a"  :  1  ,  "b"  :  2  }  ',
            b'  {  "a"  :  1  ,  "type"  :  "Test1"  ,  "b"  :  2  }  ',
            b'  {  "a"  :  1  ,  "b"  :  2  ,  "type"  :  "Test1"  }  ',
        ],
    )
    def test_decode_struct_union_ignores_whitespace(self, s):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=True)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=True)

        res = _json_decode(s, type=Test1 | Test2)
        assert res == Test1(1, 2)

    @pytest.mark.parametrize(
        "s",
        [
            b'  {  "type"  :  -123  ,  "a"  :  1  ,  "b"  :  2  }  ',
            b'  {  "a"  :  1  ,  "type"  :  -123  ,  "b"  :  2  }  ',
            b'  {  "a"  :  1  ,  "b"  :  2  ,  "type"  :  -123  }  ',
        ],
    )
    def test_decode_struct_union_int_tag_ignores_whitespace(self, s):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=-123)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=123)

        res = _json_decode(s, type=Test1 | Test2)
        assert res == Test1(1, 2)


class TestStructArray:
    @pytest.mark.parametrize("tag", [False, True])
    def test_encode_empty_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(array_like=True, tag=tag)

        s = _json_encode(Test())
        if tag:
            assert s == b'["Test"]'
        else:
            assert s == b"[]"

    @pytest.mark.parametrize("tag", [False, True])
    def test_encode_one_field_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(array_like=True, tag=tag)
            a: int

        s = _json_encode(Test(a=1))
        if tag:
            assert s == b'["Test",1]'
        else:
            assert s == b"[1]"

    @pytest.mark.parametrize("tag", [False, True])
    def test_encode_two_field_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(array_like=True, tag=tag)
            a: int
            b: str

        s = _json_encode(Test(a=1, b="two"))
        if tag:
            assert s == b'["Test",1,"two"]'
        else:
            assert s == b'[1,"two"]'

    def test_struct_array_like(self):
        dec = JSONDecoder(PersonArray)

        x = PersonArray(first="harry", last="potter", age=13)
        a = _json_encode(x)
        assert _json_encode(("harry", "potter", 13, False)) == a
        assert dec.decode(a) == x

        with pytest.raises(
            structtype.ValidationError, match="Expected `array`, got `int`"
        ):
            dec.decode(b"1")

        # Wrong field type
        bad = _json_encode(("harry", "potter", "thirteen"))
        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `int`, got `str` - at `\$\[2\]`",
        ):
            dec.decode(bad)

        # Missing fields
        bad = _json_encode(("harry", "potter"))
        with pytest.raises(
            structtype.ValidationError,
            match="Expected `array` of at least length 3, got 2",
        ):
            dec.decode(bad)

        bad = _json_encode(())
        with pytest.raises(
            structtype.ValidationError,
            match="Expected `array` of at least length 3, got 0",
        ):
            dec.decode(bad)

        # Extra fields ignored
        dec2 = JSONDecoder(list[PersonArray])
        msg = _json_encode(
            [
                ("harry", "potter", 13, False, 1, 2, 3, 4),
                ("ron", "weasley", 13, False, 5, 6),
            ]
        )
        res = dec2.decode(msg)
        assert res == [
            PersonArray("harry", "potter", 13),
            PersonArray("ron", "weasley", 13),
        ]

        # Defaults applied
        res = dec.decode(_json_encode(("harry", "potter", 13)))
        assert res == PersonArray("harry", "potter", 13)
        assert res.prefect is False

    def test_forbid_unknown_fields_untagged_json_message(self):
        class Arr(structtype.Struct):
            struct_config = StructConfig(
                array_like=True, forbid_unknown_fields=True
            )
            a: int
            b: int

        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `array` of at most length 2, got 3",
        ):
            _json_decode(b"[1,2,3]", type=Arr)

    def test_forbid_unknown_fields_untagged_validate_message(self):
        class Arr(structtype.Struct):
            struct_config = StructConfig(
                array_like=True, forbid_unknown_fields=True
            )
            a: int
            b: int

        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `array` of at most length 2, got 3",
        ):
            Arr.struct_validate([1, 2, 3])

    def test_forbid_unknown_fields_tagged_json_message(self):
        class Arr(structtype.Struct):
            struct_config = StructConfig(
                array_like=True, tag="Arr", forbid_unknown_fields=True
            )
            a: int
            b: int

        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `array` of at most length 3, got 4",
        ):
            _json_decode(b'["Arr",1,2,3]', type=Arr)

    def test_forbid_unknown_fields_tagged_validate_message(self):
        class Arr(structtype.Struct):
            struct_config = StructConfig(
                array_like=True, tag="Arr", forbid_unknown_fields=True
            )
            a: int
            b: int

        with pytest.raises(
            structtype.ValidationError,
            match=r"Expected `array` of at most length 3, got 4",
        ):
            Arr.struct_validate(["Arr", 1, 2, 3])

    def test_struct_map_and_array_like_messages_cant_mix(self):
        array_msg = _json_encode(("harry", "potter", 13))
        map_msg = _json_encode({"first": "harry", "last": "potter", "age": 13})
        sol = Person("harry", "potter", 13)
        array_sol = PersonArray("harry", "potter", 13)

        dec = JSONDecoder(Person)
        array_dec = JSONDecoder(PersonArray)

        assert array_dec.decode(array_msg) == array_sol
        assert dec.decode(map_msg) == sol
        with pytest.raises(
            structtype.ValidationError, match="Expected `object`, got `array`"
        ):
            dec.decode(array_msg)
        with pytest.raises(
            structtype.ValidationError, match="Expected `array`, got `object`"
        ):
            array_dec.decode(map_msg)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"[", "truncated"),
            (b"[1", "truncated"),
            (b"[,]", "invalid character"),
            (b"[, 1]", "invalid character"),
            (b"[1, ]", "trailing comma in array"),
            (b"[1, 2 3]", r"expected ',' or ']'"),
        ],
    )
    def test_decode_struct_array_like_malformed(self, s, error):
        class Point(structtype.Struct):
            struct_config = StructConfig(array_like=True)
            x: int
            y: int
            z: int

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Point)

    @pytest.mark.parametrize("tag", ["Test", 123])
    def test_decode_tagged_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag, array_like=True)
            a: int
            b: int
            c: int = 0

        dec = JSONDecoder(Test)

        # Decode with tag
        res = dec.decode(_json_encode([tag, 1, 2]))
        assert res == Test(1, 2)
        res = dec.decode(_json_encode([tag, 1, 2, 3]))
        assert res == Test(1, 2, 3)

        # Trailing fields ignored
        res = dec.decode(_json_encode([tag, 1, 2, 3, 4]))
        assert res == Test(1, 2, 3)

        # Missing required field errors
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([tag, 1]))
        assert "Expected `array` of at least length 3, got 2" in str(rec.value)

        # Tag missing
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([]))
        assert "Expected `array` of at least length 3, got 0" in str(rec.value)

        # Tag incorrect type
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([123.456, 2, 3]))
        assert f"Expected `{type(tag).__name__}`" in str(rec.value)
        assert "`$[0]`" in str(rec.value)

        # Tag incorrect value
        bad = 0 if isinstance(tag, int) else "bad"
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([bad, 1, 2]))
        assert f"Invalid value {bad!r}" in str(rec.value)
        assert "`$[0]`" in str(rec.value)

        # Field incorrect type correct index
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([tag, "a", 2]))
        assert "Expected `int`, got `str`" in str(rec.value)
        assert "`$[1]`" in str(rec.value)

    @pytest.mark.parametrize("tag", ["Test", 123])
    def test_decode_tagged_empty_struct(self, tag):
        class Test(structtype.Struct):
            struct_config = StructConfig(tag=tag, array_like=True)

        dec = JSONDecoder(Test)

        # Decode with tag
        res = dec.decode(_json_encode([tag, 1, 2]))
        assert res == Test()

        # Tag missing
        with pytest.raises(structtype.ValidationError) as rec:
            dec.decode(_json_encode([]))
        assert "Expected `array` of at least length 1, got 0" in str(rec.value)


class TestStructArrayUnion:
    """Most functionality is tested in `test_common.py:TestStructUnion`, this
    only checks for malformed inputs and whitespace handling"""

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"[,]", "invalid character"),
            (b"[, 1]", "invalid character"),
            (b"[nulp]", "invalid character"),
            (b'["Test1", nulp]', "invalid character"),
            (b"[", "truncated"),
            (b'["Test1', "truncated"),
            (b'["Test1"', "truncated"),
            (b'["Test1",', "truncated"),
            (b'["Test1]', "truncated"),
            (b'["Test1", ]', "trailing comma in array"),
            (b'["Test1" g', r"expected ',' or ']'"),
            (b'["Test1", 1 g', r"expected ',' or ']'"),
            (b'["Test1", 2 3]', r"expected ',' or ']'"),
        ],
    )
    def test_decode_struct_array_like_union_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=True, array_like=True)
            x: int
            y: int
            z: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=True, array_like=True)

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1 | Test2)

    @pytest.mark.parametrize(
        "s, error",
        [
            (b"[,]", "invalid character"),
            (b"[, 1]", "invalid character"),
            (b"[nulp]", "invalid character"),
            (b"[123, nulp]", "invalid character"),
            (b"[", "truncated"),
            (b"[123.n,", "invalid number"),
            (b"[123en,", "invalid number"),
            (b"[123", "truncated"),
            (b"[123,", "truncated"),
            (b"[123, ]", "trailing comma in array"),
            (b"[123 g", r"expected ',' or ']'"),
            (b"[123, 1 g", r"expected ',' or ']'"),
        ],
    )
    def test_decode_struct_array_like_union_int_tag_malformed(self, s, error):
        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=123, array_like=True)
            x: int
            y: int
            z: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=-123, array_like=True)

        with pytest.raises(structtype.ValidationError, match=error):
            _json_decode(s, type=Test1 | Test2)

    def test_decode_struct_array_union_ignores_whitespace(self):
        s = b'  [  "Test1"  ,  1  ,  2  ]  '

        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=True, array_like=True)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=True, array_like=True)

        res = _json_decode(s, type=Test1 | Test2)
        assert res == Test1(1, 2)

    def test_decode_struct_array_union_int_tag_ignores_whitespace(self):
        s = b"  [  123  ,  1  ,  2  ]  "

        class Test1(structtype.Struct):
            struct_config = StructConfig(tag=123, array_like=True)
            a: int
            b: int

        class Test2(structtype.Struct):
            struct_config = StructConfig(tag=-123, array_like=True)

        res = _json_decode(s, type=Test1 | Test2)
        assert res == Test1(1, 2)


class TestFieldCodecAPI:
    def test_json_load_result_is_type_checked(self):
        class Msg(Struct):
            value: Annotated[
                datetime.datetime,
                Validator(lambda value: "wrong"),
            ]

        with pytest.raises(structtype.ValidationError):
            Msg.struct_validate_json(b'{"value": 0}')

    def test_json_load_result_runs_user_validator(self):
        def reject(value):
            raise ValueError("rejected")

        class Msg(Struct):
            value: Annotated[
                datetime.datetime,
                Validator(lambda value: datetime.datetime(
                        2020, 1, 1, tzinfo=datetime.timezone.utc
                    )),
                structtype.Constraint(reject),
            ]

        with pytest.raises(structtype.ValidationError, match="rejected"):
            Msg.struct_validate_json(b'{"value": 0}')

    def test_dump_load_construction(self):
        load = lambda o: complex(*o)  # noqa: E731
        dump = lambda c: (c.real, c.imag)  # noqa: E731
        v = Validator(load)
        s = Serializer(dump)
        assert v._fn is load
        assert s._fn is dump

    def test_only_dump(self):
        s = Serializer(repr)
        assert s._fn is repr

    def test_only_load(self):
        s = Validator(complex)
        assert s._fn is complex

    def test_non_callable_dump(self):
        with pytest.raises(TypeError):
            Serializer(42)

    def test_non_callable_load(self):
        with pytest.raises(TypeError):
            Validator("nope")

    def test_repr_roundtrip(self):
        def dump(c):
            return (c.real, c.imag)

        def load(o):
            return complex(*o)

        assert "_fn=" in repr(Validator(load))
        assert "_fn=" in repr(Serializer(dump))

    def test_equality(self):
        a = Serializer(repr)
        b = Serializer(repr)
        assert a == b
        assert hash(a) == hash(b)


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


class TestFieldCodecDecode:
    def test_load_roundtrip(self):
        def load(obj):
            return complex(obj[0], obj[1])

        class Msg(Struct):
            value: Annotated[complex, Validator(load)]

        out = Msg.struct_validate_json(b'{"value":[1.0,2.0]}')
        assert out.value == complex(1.0, 2.0)

    def test_load_python_obj(self):
        def load(obj):
            return complex(obj[0], obj[1])

        class Msg(Struct):
            value: Annotated[complex, Validator(load)]

        out = Msg.struct_validate({"value": [1.0, 2.0]})
        assert out.value == complex(1.0, 2.0)

    def test_nested_load(self):
        def load(obj):
            return complex(obj[0], obj[1])

        class Msg(Struct):
            values: list[Annotated[complex, Validator(load)]]

        out = Msg.struct_validate_json(b'{"values":[[1.0,2.0],[3.0,4.0]]}')
        assert out.values == [complex(1.0, 2.0), complex(3.0, 4.0)]

    def test_protocol_fallback_when_no_load(self):
        # A Serializer with only `dump` must not break decode of a protocol type
        class Msg(Struct):
            value: Annotated[Point, Serializer(lambda p: p.struct_dump())]

        out = Msg.struct_validate_json(b'{"value":{"x":1,"y":2}}')
        assert out.value == Point(1, 2)

    def test_load_errors_wrap(self):
        def load(obj):
            raise ValueError("bad")

        class Msg(Struct):
            value: Annotated[complex, Validator(load)]

        with pytest.raises(structtype.ValidationError):
            Msg.struct_validate_json(b'{"value":[1.0,2.0]}')

    def test_validate_self_preserved(self):
        def load(obj):
            return complex(obj[0], obj[1])

        class Msg(Struct):
            value: Annotated[complex, Validator(load)]

        m = Msg(complex(1.0, 2.0))
        m.struct_check_types()  # must not call load on the already-valid value

    def test_native_type_codec_errors(self):
        # Raised at class definition: the class-creation codec walker
        # (Task 3) validates the annotation eagerly.
        with pytest.raises(TypeError):

            class Bad(Struct):
                value: Annotated[int, Serializer(str)]

    def test_union_codec_errors(self):
        with pytest.raises(TypeError):

            class Bad(Struct):
                value: Annotated[int | str, Serializer(str)]


class TestFieldCodecClassCreation:
    def test_native_type_errors_at_definition(self):
        with pytest.raises(TypeError):

            class Bad(Struct):
                value: Annotated[int, Serializer(str)]

    def test_union_errors_at_definition(self):
        with pytest.raises(TypeError):

            class Bad(Struct):
                value: Annotated[int | str, Serializer(str)]

    def test_conflicting_dump_same_field_errors(self):
        def dump_a(c):
            return (c.real,)

        def dump_b(c):
            return (c.imag,)

        with pytest.raises(TypeError):

            class Bad(Struct):
                value: Annotated[
                    tuple[
                        Annotated[complex, Serializer(dump_a)],
                        Annotated[complex, Serializer(dump_b)],
                    ],
                    None,
                ]

    def test_same_dump_same_field_ok(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            a: Annotated[complex, Serializer(dump)]
            b: Annotated[complex, Serializer(dump)]

        assert Msg(complex(1, 2), complex(3, 4)) is not None

    def test_inheritance(self):
        def dump(c):
            return (c.real, c.imag)

        class Base(Struct):
            value: Annotated[complex, Serializer(dump)]

        class Sub(Base):
            other: int

        assert (
            Sub(complex(1, 2), 3).struct_dump_json() == b'{"value":[1.0,2.0],"other":3}'
        )

    def test_optional_complex_roundtrip(self):
        def dump(c):
            return (c.real, c.imag)

        def load(v):
            return complex(v[0], v[1])

        class Msg(Struct):
            value: Annotated[complex, Validator(load), Serializer(dump)] | None

        assert Msg(complex(1, 2)).struct_dump_json() == b'{"value":[1.0,2.0]}'
        assert Msg(None).struct_dump_json() == b'{"value":null}'
        assert Msg.struct_validate_json(b'{"value":null}').value is None

    def test_codec_union_outside_works(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            value: Annotated[complex, Serializer(dump)] | None

        assert Msg(complex(1, 2)).struct_dump_json() == b'{"value":[1.0,2.0]}'
        assert Msg(None).struct_dump_json() == b'{"value":null}'


class TestFieldCodecEncode:
    def test_dump_roundtrip(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            value: Annotated[complex, Serializer(dump)]

        assert Msg(complex(1.0, 2.0)).struct_dump_json() == b'{"value":[1.0,2.0]}'

    def test_dump_builtins_path(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            value: Annotated[complex, Serializer(dump)]

        assert Msg(complex(1.0, 2.0)).struct_dump() == {"value": (1.0, 2.0)}

    def test_nested_dump(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            values: list[Annotated[complex, Serializer(dump)]]

        assert Msg([complex(1.0, 2.0)]).struct_dump_json() == b'{"values":[[1.0,2.0]]}'

    def test_dict_value_dump(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            mapping: dict[str, Annotated[complex, Serializer(dump)]]

        assert Msg({"a": complex(1.0, 2.0)}).struct_dump_json() == b'{"mapping":{"a":[1.0,2.0]}}'

    def test_mro_subclass_dispatch(self):
        class Base:
            def __init__(self, v):
                self.v = v

        class Sub(Base):
            pass

        def dump(b):
            return b.v

        class Msg(Struct):
            value: Annotated[Base, Serializer(dump)]

        assert Msg(Sub(5)).struct_dump_json() == b'{"value":5}'

    def test_array_like_struct(self):
        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            struct_config = StructConfig(array_like=True)
            value: Annotated[complex, Serializer(dump)]

        assert Msg(complex(1.0, 2.0)).struct_dump_json() == b'[[1.0,2.0]]'

    def test_per_field_different_codecs(self):
        def dump_a(c):
            return (c.real, c.imag)

        def dump_b(c):
            return c.real

        class Msg(Struct):
            a: Annotated[complex, Serializer(dump_a)]
            b: Annotated[complex, Serializer(dump_b)]

        assert Msg(complex(1.0, 2.0), complex(3.0, 4.0)).struct_dump_json() == \
            b'{"a":[1.0,2.0],"b":3.0}'

    def test_optional_parameterized_generic_dump(self):
        class Msg(Struct):
            values: Annotated[set[int], Serializer(lambda s: {"w": sorted(s)})] | None = None

        assert Msg({3, 1, 2}).struct_dump_json() == b'{"values":{"w":[1,2,3]}}'
        assert Msg(None).struct_dump_json() == b'{"values":null}'

    def test_union_multi_member_serializer_rejected(self):
        def dump(x):
            return type(x).__name__

        with pytest.raises(TypeError, match="concrete type"):

            class Msg(Struct):
                values: Annotated[
                    Union[datetime.date, set[int]], Serializer(dump)
                ]

    def test_optional_custom_generic_dump(self):
        T = TypeVar("T")

        class Box(Generic[T]):
            def __init__(self, v):
                self.v = v

        def dump(b):
            return {"v": b.v}

        class Msg(Struct):
            box: Annotated[Box[int], Serializer(dump)] | None = None

        assert Msg(Box(5)).struct_dump_json() == b'{"box":{"v":5}}'
        assert Msg(None).struct_dump_json() == b'{"box":null}'

    def test_codec_miss_falls_through_to_protocol(self):
        class Point:
            def __init__(self, x, y):
                self.x, self.y = x, y

            def struct_dump(self):
                return {"x": self.x, "y": self.y}

            @classmethod
            def struct_validate(cls, o):
                return cls(o["x"], o["y"])

        def dump(c):
            return (c.real, c.imag)

        class Msg(Struct):
            value: Annotated[tuple[Annotated[complex, Serializer(dump)], Point], None]

        assert (
            Msg((complex(1, 2), Point(3, 4))).struct_dump_json()
            == b'{"value":[[1.0,2.0],{"x":3,"y":4}]}'
        )
        assert Msg((complex(1, 2), Point(3, 4))).struct_dump() == {
            "value": ((1.0, 2.0), {"x": 3, "y": 4})
        }


class TestDictKeyCodec:
    """Dict-key Serializer codecs — struct_dump respects codecs for keys."""

    def test_dict_key_codec_struct_dump(self):
        def dump(c):
            return f"{c.real}+{c.imag}j"

        def load(v):
            return complex(v)

        class Msg(Struct):
            v: dict[
                Annotated[complex, Validator(load), Serializer(dump)], int
            ]

        msg = Msg({complex(1, 2): 10})
        assert msg.struct_dump() == {"v": {"1.0+2.0j": 10}}

    def test_dict_key_codec_struct_dump_datetime(self):
        def dump(d):
            return d.strftime("%Y")

        def load(v):
            return datetime.datetime(int(v), 1, 1)

        class Msg(Struct):
            v: dict[
                Annotated[datetime.datetime, Validator(load), Serializer(dump)],
                int,
            ]

        dt = datetime.datetime(2026, 6, 15)
        msg = Msg({dt: 42})
        assert msg.struct_dump() == {"v": {"2026": 42}}

    def test_dict_key_codec_struct_validate(self):
        def load(v):
            return complex(v[0], v[1])

        class Msg(Struct):
            v: dict[
                Annotated[complex, Validator(load), Serializer(lambda c: [c.real, c.imag])],
                int,
            ]

        msg = Msg.struct_validate({"v": {complex(3, 4): 7}})
        assert msg.v == {complex(3, 4): 7}

    def test_dict_key_codec_optional_none(self):
        def dump(c):
            return [c.real, c.imag]

        def load(v):
            return complex(v[0], v[1])

        class Msg(Struct):
            v: Optional[
                dict[
                    Annotated[complex, Validator(load), Serializer(dump)],
                    int,
                ]
            ]

        msg = Msg(None)
        assert msg.struct_dump() == {"v": None}


class TestCodecBeforeNativePriority:
    """Serializer codecs take precedence over native encoders in struct_dump
    (the builtins path), since dump_obj checks codecs before native type
    dispatch."""

    def test_str_subclass_codec_overrides_native_dump(self):
        class Lower(str):
            pass

        def custom_dump(value):
            return value.upper()

        class Msg(Struct):
            value: Annotated[Lower, Serializer(custom_dump)]

        msg = Msg(Lower("alice"))
        assert msg.struct_dump() == {"value": "ALICE"}
        assert msg.struct_dump_json() == b'{"value":"ALICE"}'

    def test_str_subclass_codec_applies_to_dict_keys(self):
        class Lower(str):
            pass

        class Msg(Struct):
            values: dict[
                Annotated[Lower, Serializer(lambda value: value.upper())],
                int,
            ]

        msg = Msg({Lower("alice"): 1})
        assert msg.struct_dump() == {"values": {"ALICE": 1}}
        assert msg.struct_dump_json() == b'{"values":{"ALICE":1}}'

    def test_same_type_str_subclass_codec_transforms_value(self):
        class Upper(str):
            pass

        def custom_dump(value):
            return Upper(value.upper())

        class Msg(Struct):
            value: Annotated[Upper, Serializer(custom_dump)]

        msg = Msg(Upper("alice"))
        assert msg.struct_dump() == {"value": "ALICE"}
        assert msg.struct_dump_json() == b'{"value":"ALICE"}'

    def test_same_type_str_subclass_codec_transforms_dict_key(self):
        class Upper(str):
            pass

        def custom_dump(value):
            return Upper(value.upper())

        class Msg(Struct):
            values: dict[
                Annotated[Upper, Serializer(custom_dump)],
                int,
            ]

        msg = Msg({Upper("alice"): 1})
        assert msg.struct_dump() == {"values": {"ALICE": 1}}
        assert msg.struct_dump_json() == b'{"values":{"ALICE":1}}'

    def test_str_subclass_without_codec_uses_native_dump(self):
        class Lower(str):
            pass

        class Msg(Struct):
            value: Lower

        msg = Msg(Lower("alice"))
        assert msg.struct_dump() == {"value": "alice"}
        assert msg.struct_dump_json() == b'{"value":"alice"}'

    def test_datetime_codec_overrides_native_struct_dump(self):
        def custom_dump(d):
            return {"year": d.year, "month": d.month}

        class Msg(Struct):
            v: Annotated[datetime.datetime, Serializer(custom_dump)]

        msg = Msg(datetime.datetime(2026, 3, 15))
        assert msg.struct_dump() == {"v": {"year": 2026, "month": 3}}

    def test_uuid_codec_overrides_native_struct_dump(self):
        def custom_dump(u):
            return u.hex

        class Msg(Struct):
            v: Annotated[uuid.UUID, Serializer(custom_dump)]

        u = uuid.UUID("c4524ac0-e81e-4aa8-a595-0aec605a659a")
        msg = Msg(u)
        assert msg.struct_dump() == {"v": u.hex}

    def test_bytes_codec_overrides_native_struct_dump(self):
        def custom_dump(b):
            return len(b)

        class Msg(Struct):
            v: Annotated[bytes, Serializer(custom_dump)]

        msg = Msg(b"hello")
        assert msg.struct_dump() == {"v": 5}

    def test_decimal_codec_overrides_native_struct_dump(self):
        def custom_dump(d):
            return float(d)

        class Msg(Struct):
            v: Annotated[
                decimal.Decimal, Validator(decimal.Decimal), Serializer(custom_dump)
            ]

        msg = Msg(decimal.Decimal("3.14"))
        assert msg.struct_dump() == {"v": 3.14}

    def test_codec_overrides_native_in_list_element(self):
        def custom_dump(d):
            return d.year

        class Msg(Struct):
            v: list[Annotated[datetime.datetime, Serializer(custom_dump)]]

        msg = Msg([datetime.datetime(2026, 1, 1), datetime.datetime(2027, 6, 15)])
        assert msg.struct_dump() == {"v": [2026, 2027]}

    @pytest.mark.parametrize(
        "tp,value,expected_json,load_fn",
        [
            (
                datetime.datetime,
                datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
                b'{"v":"2026-01-01T00:00:00+00:00"}',
                lambda v: datetime.datetime.fromisoformat(v),
            ),
            (
                datetime.date,
                datetime.date(2026, 3, 15),
                b'{"v":"2026-03-15"}',
                lambda v: datetime.date.fromisoformat(v),
            ),
            (
                datetime.time,
                datetime.time(12, 30),
                b'{"v":"12:30:00"}',
                lambda v: datetime.time.fromisoformat(v),
            ),
            (
                datetime.timedelta,
                datetime.timedelta(hours=1),
                b'{"v":3600.0}',
                lambda v: datetime.timedelta(seconds=v),
            ),
            (
                uuid.UUID,
                uuid.UUID("c4524ac0-e81e-4aa8-a595-0aec605a659a"),
                b'{"v":"c4524ac0e81e4aa8a5950aec605a659a"}',
                None,
            ),
            (
                decimal.Decimal,
                decimal.Decimal("3.14"),
                b'{"v":3.14}',
                None,
            ),
            (
                set,
                {1, 2, 3},
                b'{"v":[1,2,3]}',
                set,
            ),
            (
                frozenset,
                frozenset({1, 2}),
                b'{"v":[1,2]}',
                frozenset,
            ),
            (
                bytes,
                b"hello",
                b'{"v":5}',
                None,
            ),
            (
                bytearray,
                bytearray(b"xyz"),
                b'{"v":3}',
                None,
            ),
        ],
        ids=[
            "datetime",
            "date",
            "time",
            "timedelta",
            "uuid",
            "decimal",
            "set",
            "frozenset",
            "bytes",
            "bytearray",
        ],
    )
    def test_codec_overrides_native_struct_dump_json(
        self, tp, value, expected_json, load_fn
    ):
        def custom_dump(v):
            if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
                return v.isoformat()
            if isinstance(v, datetime.timedelta):
                return v.total_seconds()
            if isinstance(v, uuid.UUID):
                return v.hex
            if isinstance(v, decimal.Decimal):
                return float(v)
            if isinstance(v, (set, frozenset)):
                return sorted(v)
            if isinstance(v, (bytes, bytearray)):
                return len(v)
            raise TypeError(f"unexpected type {type(v)}")

        ann = Annotated[tp, Validator(load_fn), Serializer(custom_dump)]
        ns = {"__annotations__": {"v": ann}, "__module__": __name__}
        Msg = type("Msg", (Struct,), ns)

        msg = Msg(value)
        buf = msg.struct_dump_json()
        assert buf == expected_json
        if load_fn is not None:
            assert Msg.struct_validate_json(buf) == msg

    def test_codec_overrides_native_enum_struct_dump_json(self):
        class Color(enum.Enum):
            RED = "red"
            BLUE = "blue"

        def custom_dump(c):
            return c.value.upper()

        class Msg(Struct):
            v: Annotated[Color, Serializer(custom_dump)]

        msg = Msg(Color.RED)
        buf = msg.struct_dump_json()
        assert buf == b'{"v":"RED"}'


class TestHooksRemovedFromStruct:
    def test_struct_dump_json_rejects_enc_hook(self):
        class Msg(Struct):
            x: int
        with pytest.raises(TypeError, match="Annotated"):
            Msg(1).struct_dump_json(enc_hook=str)

    def test_struct_dump_rejects_enc_hook(self):
        class Msg(Struct):
            x: int
        with pytest.raises(TypeError):
            Msg(1).struct_dump(enc_hook=str)

    def test_struct_validate_json_rejects_dec_hook(self):
        class Msg(Struct):
            x: int
        with pytest.raises(TypeError):
            Msg.struct_validate_json(b'{"x":1}', dec_hook=str)

    def test_struct_validate_rejects_dec_hook(self):
        class Msg(Struct):
            x: int
        with pytest.raises(TypeError):
            Msg.struct_validate({"x": 1}, dec_hook=str)

    def test_other_kwargs_still_work(self):
        class Msg(Struct):
            x: int
        assert Msg(1).struct_dump_json(sort_keys=True) == b'{"x":1}'
        assert Msg(1).struct_dump(sort_keys=True) == {"x": 1}
        assert Msg.struct_validate_json(b'{"x":1}', strict=False).x == 1
        assert Msg.struct_validate({"x": 1}, strict=False, from_attributes=True).x == 1


class TestLaxDecoding:
    """`strict=False` accepts numeric/string coercions that strict decoding
    rejects."""

    def _struct(self, ann):
        return type(
            "Lax_" + getattr(ann, "__name__", "T"), (Struct,), {"__annotations__": {"v": ann}}
        )

    def test_datetime_from_epoch_int(self):
        cls = self._struct(datetime.datetime)
        msg = b'{"v": 1600000000}'
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(msg)
        out = cls.struct_validate_json(msg, strict=False)
        assert out.v == datetime.datetime(2020, 9, 13, 12, 26, 40, tzinfo=datetime.timezone.utc)

    def test_datetime_from_epoch_float(self):
        cls = self._struct(datetime.datetime)
        out = cls.struct_validate_json(b'{"v": 1600000000.25}', strict=False)
        assert out.v == datetime.datetime(
            2020, 9, 13, 12, 26, 40, 250000, tzinfo=datetime.timezone.utc
        )

    def test_datetime_from_negative_float_fraction(self):
        cls = self._struct(datetime.datetime)
        out = cls.struct_validate_json(b'{"v": -0.5}', strict=False)
        assert out.v == datetime.datetime(1969, 12, 31, 23, 59, 59, 500000, tzinfo=datetime.timezone.utc)

    def test_datetime_uint64_overflow_errors(self):
        cls = self._struct(datetime.datetime)
        with pytest.raises(structtype.ValidationError, match="Timestamp is out of range"):
            cls.struct_validate_json(b'{"v": 18446744073709551615}', strict=False)

    def test_timedelta_from_int_and_float(self):
        cls = self._struct(datetime.timedelta)
        assert cls.struct_validate_json(b'{"v": 1000}', strict=False).v == datetime.timedelta(seconds=1000)
        assert cls.struct_validate_json(b'{"v": 1.5}', strict=False).v == datetime.timedelta(seconds=1, microseconds=500000)

    def test_bool_coercions_lax_only(self):
        cls = self._struct(bool)
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(b'{"v": 1}')
        assert cls.struct_validate_json(b'{"v": 1}', strict=False).v is True
        assert cls.struct_validate_json(b'{"v": 0}', strict=False).v is False
        assert cls.struct_validate_json(b'{"v": "true"}', strict=False).v is True

    def test_int_from_string_lax_only(self):
        cls = self._struct(int)
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(b'{"v": "5"}')
        assert cls.struct_validate_json(b'{"v": "5"}', strict=False).v == 5

    @pytest.mark.parametrize(
        "literal,expected",
        [(b'"NaN"', float("nan")), (b'"inf"', float("inf")), (b'"-Infinity"', float("-inf"))],
    )
    def test_nonfinite_number_strings_lax(self, literal, expected):
        cls = self._struct(float)
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(b'{"v": ' + literal + b"}")
        out = cls.struct_validate_json(b'{"v": ' + literal + b"}", strict=False)
        if math.isnan(expected):
            assert math.isnan(out.v)
        else:
            assert out.v == expected

    def test_bigint_beyond_int64(self):
        cls = self._struct(int)
        big = 123456789012345678901234567890
        out = cls.struct_validate_json(str(big).encode().join([b'{"v": ', b"}"]), strict=False)
        assert out.v == big

    def test_integral_float_coerces_to_int_lax(self):
        cls = self._struct(int)
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(b'{"v": 3.5}', strict=False)
        assert cls.struct_validate_json(b'{"v": 3.0}', strict=False).v == 3

    def test_decimal_from_float_and_str(self):
        cls = self._struct(decimal.Decimal)
        assert cls.struct_validate_json(b'{"v": 1.75}', strict=False).v == Decimal("1.75")
        assert cls.struct_validate_json(b'{"v": "1.75"}', strict=False).v == Decimal("1.75")


class TestDumpGenericObjects:
    def test_dataclass_field_dump(self):
        @dataclass
        class DC:
            x: int
            y: str

        class Holder(Struct):
            v: Any

        p = Holder(DC(1, "a"))
        assert p.struct_dump() == {"v": {"x": 1, "y": "a"}}
        assert Holder(p.v).struct_dump_json() == b'{"v":{"x":1,"y":"a"}}'

    def test_json_encode_dataclass_directly(self):
        @dataclass
        class DC:
            x: int

        msg = JSONEncoder().encode(DC(7))
        assert json.loads(msg) == {"x": 7}

    def test_attrs_instance_dump(self):
        attr = pytest.importorskip("attr")

        @attr.s
        class AC:
            x = attr.ib(type=int)

        class Holder(Struct):
            v: Any

        p = Holder(AC(3))
        assert p.struct_dump() == {"v": {"x": 3}}

    def test_json_encode_attrs_object(self):
        attr = pytest.importorskip("attr")

        @attr.s
        class AC:
            x = attr.ib()

        assert json.loads(JSONEncoder().encode(AC(4))) == {"x": 4}


class TestEncoderAttributeGetters:
    def test_sort_keys_getter(self):
        enc = JSONEncoder(sort_keys=True)
        assert enc.sort_keys is True
        assert JSONEncoder().sort_keys is False

    def test_decimal_as_number_getter(self):
        assert JSONEncoder(decimal_as_number=True).decimal_as_number is True
        assert JSONEncoder().decimal_as_number is False

    def test_uuid_as_hex_getter(self):
        assert JSONEncoder(uuid_as_hex=True).uuid_as_hex is True
        assert JSONEncoder().uuid_as_hex is False


class TestBufferAndSkipResilience:
    def test_large_payload_roundtrip_grows_buffers(self):
        class Big(Struct):
            s: str
            xs: list[int]

        long_str = "x" * 200_001
        many = list(range(5000))
        big = Big(long_str, many)
        buf = big.struct_dump_json()
        out = Big.struct_validate_json(buf)
        assert out.s == long_str and out.xs == many

    def test_unknown_fields_skip_torture(self):
        class Msg(Struct):
            v: int

        js = (
            b'{"pad1": {"a": [1, {"b": "esc\\"aped\\u00e9"}], "c": null},'
            b' "pad2": [[[[1]]]], "pad3": "tab\\there",'
            b' "v": 9}'
        )
        assert Msg.struct_validate_json(js).v == 9


class TestRemainingCPaths:
    def test_datetime_from_negative_epoch_int(self):
        cls = type(
            "LaxNegDT", (Struct,), {"__annotations__": {"v": datetime.datetime}}
        )
        out = cls.struct_validate_json(b'{"v": -1600000000}', strict=False)
        assert out.v == datetime.datetime(1919, 4, 20, 11, 33, 20, tzinfo=datetime.timezone.utc)

    def test_timedelta_from_negative_int(self):
        cls = type("LaxNegTD", (Struct,), {"__annotations__": {"v": datetime.timedelta}})
        out = cls.struct_validate_json(b'{"v": -1000}', strict=False)
        assert out.v == datetime.timedelta(days=-1, seconds=85400)

    def test_float_constraint_checked_on_json_decode(self):
        from typing import Annotated as A

        from structtype import NumericConstraint

        class Ranged(Struct):
            x: A[float, NumericConstraint(gt=0)]

        assert Ranged.struct_validate_json(b'{"x": 1.5}').x == 1.5
        with pytest.raises(structtype.ValidationError, match="> 0"):
            Ranged.struct_validate_json(b'{"x": -1.0}')

    def test_struct_dump_sort_keys_sorts_dict_fields(self):
        class WithDict(Struct):
            d: dict[str, int]

        p = WithDict({"b": 1, "a": 2})
        assert p.struct_dump(sort_keys=True) == {"d": {"a": 2, "b": 1}}

    @pytest.mark.parametrize(
        "key, rendered",
        [
            (2, "2"),
            (10, "10"),
            (-1, "-1"),
            (1.5, "1.5"),
            (Decimal("2.50"), "2.50"),
            (uuid.UUID(int=1), "00000000-0000-0000-0000-000000000001"),
            (b"a", "YQ=="),
            (pathlib.PurePosixPath("/x"), "/x"),
            (ipaddress.IPv4Address("1.2.3.4"), "1.2.3.4"),
            (datetime.date(2020, 1, 2), "2020-01-02"),
            (datetime.time(3, 4, 5), "03:04:05"),
            (
                datetime.datetime(2020, 1, 2, 3, 4, 5),
                "2020-01-02T03:04:05",
            ),
            (datetime.timedelta(seconds=90), "PT90S"),
        ],
    )
    def test_sort_keys_stringifies_non_str_keys(self, key, rendered):
        expected = ('{"' + rendered + '":"v"}').encode()
        assert _json_encode({key: "v"}, sort_keys=True) == expected

    def test_sort_keys_stringifies_enum_keys(self):
        from enum import Enum

        class StrValued(str, Enum):
            A = "a"

        class IntValued(int, Enum):
            ONE = 1

        assert _json_encode({StrValued.A: "v"}, sort_keys=True) == b'{"a":"v"}'
        assert _json_encode({IntValued.ONE: "v"}, sort_keys=True) == b'{"1":"v"}'

    def test_sort_keys_orders_by_original_keys(self):
        assert _json_encode({2: "b", 10: "a", 1: "c"}, sort_keys=True) == (
            b'{"1":"c","2":"b","10":"a"}'
        )
        assert _json_encode({2: "b", 1.5: "a"}, sort_keys=True) == (
            b'{"1.5":"a","2":"b"}'
        )

    def test_sort_keys_orders_extended_key_types(self):
        from enum import Enum

        class Rank(str, Enum):
            LOW = "low"
            HIGH = "high"

        assert _json_encode(
            {Decimal("10"): "b", Decimal("2"): "a"}, sort_keys=True
        ) == b'{"2":"a","10":"b"}'
        assert _json_encode(
            {uuid.UUID(int=10): "b", uuid.UUID(int=2): "a"}, sort_keys=True
        ) == (
            b'{"00000000-0000-0000-0000-000000000002":"a",'
            b'"00000000-0000-0000-0000-00000000000a":"b"}'
        )
        assert _json_encode(
            {Rank.HIGH: "b", Rank.LOW: "a"}, sort_keys=True
        ) == b'{"high":"b","low":"a"}'
        assert _json_encode(
            {
                datetime.datetime(2020, 1, 2): "b",
                datetime.datetime(2020, 1, 1): "a",
            },
            sort_keys=True,
        ) == (
            b'{"2020-01-01T00:00:00":"a","2020-01-02T00:00:00":"b"}'
        )

    def test_sort_keys_mixed_incomparable_keys_raise_type_error(self):
        with pytest.raises(
            TypeError, match="not supported between instances"
        ):
            _json_encode({1: "int", "1": "str"}, sort_keys=True)

    def test_sort_keys_uuid_as_hex_key(self):
        key = uuid.UUID(int=1)
        assert _json_encode({key: "v"}, sort_keys=True, uuid_as_hex=True) == (
            b'{"00000000000000000000000000000001":"v"}'
        )

    @pytest.mark.parametrize(
        "key, rendered",
        [(float("inf"), "inf"), (float("-inf"), "-inf")],
    )
    def test_sort_keys_nonfinite_float_keys(self, key, rendered):
        expected = ('{"' + rendered + '":"v"}').encode()
        assert _json_encode({key: "v"}, sort_keys=True) == expected

    def test_sort_keys_rejects_stringified_key_collision(self):
        nan1, nan2 = float("nan"), float("nan")
        with pytest.raises(
            structtype.SerializationError,
            match=r"Duplicate JSON object key 'nan'",
        ):
            _json_encode({nan1: "a", nan2: "b"}, sort_keys=True)

    def test_unsorted_json_allows_stringified_key_collision(self):
        assert _json_encode({1: "int", "1": "str"}) == b'{"1":"int","1":"str"}'

    def test_decimal_as_number_struct_dump_json(self):
        class WithDecimal(Struct):
            v: Decimal

        obj = WithDecimal(Decimal("1.5"))
        assert obj.struct_dump_json() == b'{"v":"1.5"}'
        assert obj.struct_dump_json(decimal_as_number=True) == b'{"v":1.5}'

    def test_uuid_as_hex_struct_dump_json(self):
        u = uuid.UUID("c4524ac0-e81e-4aa8-a595-0aec605a659a")

        class WithUuid(Struct):
            v: uuid.UUID

        obj = WithUuid(u)
        canonical = obj.struct_dump_json()
        assert canonical == b'{"v":"c4524ac0-e81e-4aa8-a595-0aec605a659a"}'
        hexed = obj.struct_dump_json(uuid_as_hex=True)
        assert hexed == b'{"v":"c4524ac0e81e4aa8a5950aec605a659a"}'
        # Decoding accepts both forms
        assert WithUuid.struct_validate_json(hexed) == obj
        assert WithUuid.struct_validate_json(canonical) == obj

        adapter = structtype.StructAdapter(uuid.UUID)
        assert adapter.struct_dump_json(u, uuid_as_hex=True) == (
            b'"c4524ac0e81e4aa8a5950aec605a659a"'
        )
        assert adapter.struct_dump_json(u) == (
            b'"c4524ac0-e81e-4aa8-a595-0aec605a659a"'
        )


class TestPathAndIpAddress:
    def test_encode_path(self):
        class WithPath(Struct):
            v: pathlib.Path

        p = pathlib.Path("/tmp/a b")
        s = os.fspath(p)
        obj = WithPath(p)
        expected = json.dumps({"v": s}, separators=(",", ":")).encode()
        assert obj.struct_dump_json() == expected
        assert obj.struct_dump() == {"v": s}

    @pytest.mark.parametrize(
        "annotation,value,encoded",
        [
            (ipaddress.IPv4Address, ipaddress.IPv4Address("1.2.3.4"), b'"1.2.3.4"'),
            (ipaddress.IPv6Address, ipaddress.IPv6Address("::1"), b'"::1"'),
            (
                ipaddress.IPv6Address,
                ipaddress.IPv6Address("2001:db8::1"),
                b'"2001:db8::1"',
            ),
        ],
    )
    def test_encode_ip_address(self, annotation, value, encoded):
        assert JSONEncoder().encode(value) == encoded
        cls = type("WithIp", (Struct,), {"__annotations__": {"v": annotation}})
        assert cls(value).struct_dump_json() == b'{"v":' + encoded + b"}"

    @pytest.mark.parametrize("strict", [True, False])
    def test_decode_path(self, strict):
        cls = type("WithPath", (Struct,), {"__annotations__": {"v": pathlib.Path}})
        out = cls.struct_validate({"v": "/tmp/a"}, strict=strict)
        assert out.v == pathlib.Path("/tmp/a")
        out = cls.struct_validate_json(b'{"v":"/tmp/a"}', strict=strict)
        assert out.v == pathlib.Path("/tmp/a")

    @pytest.mark.parametrize("strict", [True, False])
    @pytest.mark.parametrize(
        "annotation,text,expected",
        [
            (ipaddress.IPv4Address, "1.2.3.4", ipaddress.IPv4Address("1.2.3.4")),
            (ipaddress.IPv6Address, "::1", ipaddress.IPv6Address("::1")),
        ],
    )
    def test_decode_ip_address(self, annotation, text, expected, strict):
        cls = type("WithIp", (Struct,), {"__annotations__": {"v": annotation}})
        assert cls.struct_validate({"v": text}, strict=strict).v == expected
        assert cls.struct_validate_json(
            b'{"v":"' + text.encode() + b'"}', strict=strict
        ).v == expected

    def test_no_int_coercion_for_path(self):
        cls = type("WithPath", (Struct,), {"__annotations__": {"v": pathlib.Path}})
        with pytest.raises(structtype.ValidationError, match="Expected `path`"):
            cls.struct_validate({"v": 5}, strict=False)

    def test_decode_invalid_ip_errors(self):
        cls4 = type("WithIp4", (Struct,), {"__annotations__": {"v": ipaddress.IPv4Address}})
        with pytest.raises(structtype.ValidationError, match="Invalid IPv4 address"):
            cls4.struct_validate_json(b'{"v":"not-an-ip"}', strict=False)
        # Wrong version is rejected
        with pytest.raises(structtype.ValidationError, match="Invalid IPv4 address"):
            cls4.struct_validate_json(b'{"v":"::1"}', strict=False)

        cls6 = type("WithIp6", (Struct,), {"__annotations__": {"v": ipaddress.IPv6Address}})
        with pytest.raises(structtype.ValidationError, match="Invalid IPv6 address"):
            cls6.struct_validate_json(b'{"v":"1.2.3.4"}', strict=False)

    def test_no_int_coercion_for_ip(self):
        cls = type("WithIp4", (Struct,), {"__annotations__": {"v": ipaddress.IPv4Address}})
        with pytest.raises(structtype.ValidationError, match="Expected `ipv4`"):
            cls.struct_validate({"v": 16909060}, strict=False)

    @pytest.mark.parametrize(
        "key,annotation",
        [
            (pathlib.Path("/tmp/x"), dict[pathlib.Path, int]),
            (ipaddress.IPv4Address("1.2.3.4"), dict[ipaddress.IPv4Address, int]),
            (ipaddress.IPv6Address("::1"), dict[ipaddress.IPv6Address, int]),
        ],
    )
    def test_dict_keys(self, key, annotation):
        from structtype._core import _dump

        msg = {key: 1}
        body = _json_encode(_dump(msg, str_keys=True))
        encoded = b'{"v":' + body + b"}"
        cls = type("Keys", (Struct,), {"__annotations__": {"v": annotation}})
        assert cls.struct_validate_json(encoded).v == msg

    def test_serializer_allowed(self):
        ann = Annotated[
            ipaddress.IPv4Address,
            Validator(ipaddress.IPv4Address), Serializer(str),
        ]
        cls = type("WithCodec", (Struct,), {"__annotations__": {"v": ann}})
        obj = cls(ipaddress.IPv4Address("1.2.3.4"))
        assert obj.struct_dump_json() == b'{"v":"1.2.3.4"}'


class TestSubMicrosecondRounding:
    def test_time_7_digit_fraction_rounds_up(self):
        cls = type("RT", (Struct,), {"__annotations__": {"v": datetime.time}})
        out = cls.struct_validate_json(b'{"v": "01:02:03.1234567"}', strict=False)
        assert out.v == datetime.time(1, 2, 3, 123457)

    def test_datetime_7_digit_fraction_rounds_up(self):
        cls = type("RDT", (Struct,), {"__annotations__": {"v": datetime.datetime}})
        out = cls.struct_validate_json(
            b'{"v": "2020-01-01T00:00:00.1234567"}', strict=False
        )
        assert out.v == datetime.datetime(2020, 1, 1, 0, 0, 0, 123457)


class TestGcTraversal:
    def test_literal_structs_alive_across_gc(self):
        from typing import Literal as Lit

        class LitHold(Struct):
            v: Lit["a", "b"] = "a"

        keep = [LitHold(), LitHold("b")]
        for _ in range(3):
            gc.collect()
        assert keep[1].v == "b"


def test_bool_from_negative_int_lax_hits_int64_path():
    cls = type("LaxNegBool", (Struct,), {"__annotations__": {"v": bool}})
    with pytest.raises(structtype.ValidationError, match="Expected `bool`"):
        cls.struct_validate_json(b'{"v": -1}', strict=False)


@requires_subprocess
def test_literal_info_shutdown_teardown_subprocess():
    """A child interpreter creating Literal-backed structs then exiting merges
    its shutdown-time teardown into the same coverage data."""
    import sys

    code = (
        "from typing import Literal\n"
        "from structtype import Struct\n"
        "class L(Struct):\n"
        "    v: Literal['a', 'b'] = 'a'\n"
        "assert L().v == 'a'\n"
        "import gc; gc.collect()\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=120)
    assert proc.returncode == 0, proc.stderr


class TestEncoderOptionValidation:
    def test_uuid_as_hex_is_truthy_checked(self):
        # non-bool values are accepted and normalized by truthiness
        assert JSONEncoder(uuid_as_hex=1).uuid_as_hex is True
        assert JSONEncoder(uuid_as_hex=None).uuid_as_hex is False

    def test_decimal_as_number_is_truthy_checked(self):
        # non-bool values are accepted and normalized by truthiness
        assert JSONEncoder(decimal_as_number=1).decimal_as_number is True
        assert JSONEncoder(decimal_as_number=None).decimal_as_number is False

    def test_sort_keys_is_truthy_checked(self):
        # non-bool values are accepted and normalized by truthiness
        assert JSONEncoder(sort_keys="yes").sort_keys is True

    def test_encode_unsupported_object(self):
        with pytest.raises(
            structtype.SerializationError, match="Encoding objects of type object"
        ):
            JSONEncoder().encode(object())

    def test_encode_set_of_frozensets(self):
        assert JSONEncoder().encode({frozenset([1])}) == b"[[1]]"


class TestCustomCodecErrorPaths:
    def _struct(self, *metadata):
        return type(
            "CodecT",
            (Struct,),
            {
                "__annotations__": {
                    "t": Annotated[self._target(), *metadata]
                }
            },
        )

    def _target(self):
        class T:
            def __init__(self, v):
                self.v = v

        return T

    def test_load_exception_propagates(self):
        import structtype as st

        target = self._target()

        def bad_load(v):
            raise RuntimeError("boom")

        ser = st.Validator(bad_load), st.Serializer(lambda t: t.v)
        cls = self._struct(*ser)
        with pytest.raises(RuntimeError, match="boom"):
            cls.struct_validate_json(b'{"t": 5}')

    def test_load_return_value_trusted(self):
        import structtype as st

        ser = st.Validator(lambda v: 42), st.Serializer(int)
        cls = self._struct(*ser)
        out = cls.struct_validate_json(b'{"t": 5}')
        assert out.t == 42


class TestMalformedTemporalStrings:
    @pytest.mark.parametrize("bad", [b'"PT"', b'"1S"', b'"P999999999999DT23H"'])
    def test_invalid_durations(self, bad):
        cls = type("TDm", (Struct,), {"__annotations__": {"v": datetime.timedelta}})
        with pytest.raises(structtype.ValidationError):
            cls.struct_validate_json(b'{"v": ' + bad + b"}")

    @pytest.mark.parametrize("bad", [b'"nonsense"', b'""'])
    def test_invalid_datetimes(self, bad):
        cls = type("DTm", (Struct,), {"__annotations__": {"v": datetime.datetime}})
        with pytest.raises(
            structtype.ValidationError, match="Invalid RFC3339 encoded datetime"
        ):
            cls.struct_validate_json(b'{"v": ' + bad + b"}")


class _RaisingBool:
    """Object whose truthiness test fails."""

    def __bool__(self):
        raise RuntimeError("boom")


class TestReinitReferenceLifecycle:
    """Re-initializing a Decoder must not leak the state held by a previous
    initialization (upstream msgspec gh-1040 class of bug)."""

    def test_encoder_failed_reinit_preserves_config(self):
        enc = JSONEncoder(decimal_as_number=True)
        with pytest.raises(RuntimeError, match="boom"):
            enc.__init__(decimal_as_number=_RaisingBool())
        # The encoder keeps its previous configuration and stays usable
        assert enc.decimal_as_number is True
        assert enc.encode(Decimal("1.5")) == b"1.5"

    def test_removed_decimal_format_kwarg_rejected(self):
        enc = JSONEncoder()
        with pytest.raises(TypeError, match="takes no keyword arguments"):
            enc.encode(Decimal("1.5"), decimal_format="number")
        with pytest.raises(TypeError, match="takes no keyword arguments"):
            enc.encode(uuid.UUID("c4524ac0-e81e-4aa8-a595-0aec605a659a"), uuid_format="hex")

        class WithDecimal(Struct):
            v: Decimal

        obj = WithDecimal(Decimal("1.5"))
        with pytest.raises(TypeError):
            obj.struct_dump_json(decimal_format="number")
        with pytest.raises(TypeError):
            structtype.StructAdapter(Decimal).struct_dump_json(
                Decimal("1.5"), decimal_format="number"
            )
        with pytest.raises(TypeError):
            obj.struct_dump_json(uuid_format="hex")
        with pytest.raises(TypeError):
            structtype.StructAdapter(Decimal).struct_dump_json(
                Decimal("1.5"), uuid_format="hex"
            )

    def test_decoder_reinit_no_leak(self):
        t = list[list[int]]
        base = sys.getrefcount(t)

        dec = JSONDecoder(t)
        assert sys.getrefcount(t) == base + 1

        # Re-initializing with the same type must not accumulate refs
        dec.__init__(t)
        dec.__init__(t)
        assert sys.getrefcount(t) == base + 1
        assert dec.decode(b"[[1]]") == [[1]]

        # Switching away drops the reference
        dec.__init__(int)
        assert sys.getrefcount(t) == base

    def test_decoder_failed_reinit_preserves_config(self):
        t = list[list[int]]
        base = sys.getrefcount(t)
        dec = JSONDecoder(t)

        with pytest.raises(TypeError, match="is not supported"):
            dec.__init__(type=123)

        # Old configuration and refcount are untouched
        assert dec.decode(b"[[1]]") == [[1]]
        assert sys.getrefcount(t) == base + 1

    def test_decoder_failed_reinit_preserves_strict(self):
        dec = JSONDecoder(int, strict=True)

        with pytest.raises(TypeError, match="is not supported"):
            dec.__init__(object(), strict=False)

        # A failed re-init must not change the working configuration
        assert dec.strict is True


class TestTimedeltaEdgeCases:
    """ISO-8601 duration parsing/encoding edge cases (signs, all components,
    fractional units, malformed input)."""

    @staticmethod
    def _msg():
        class Msg(Struct):
            t: datetime.timedelta

        return Msg

    def test_roundtrip(self):
        Msg = self._msg()
        cases = [
            datetime.timedelta(0),
            datetime.timedelta(microseconds=1),
            datetime.timedelta(seconds=1),
            datetime.timedelta(
                days=1, hours=2, minutes=3, seconds=4, microseconds=500000
            ),
            datetime.timedelta(seconds=-5),
            datetime.timedelta(days=-1, seconds=1),
        ]
        for value in cases:
            buf = Msg(value).struct_dump_json()
            assert Msg.struct_validate_json(buf).t == value

    def test_encode_format(self):
        Msg = self._msg()
        assert Msg(datetime.timedelta(0)).struct_dump_json() == b'{"t":"P0D"}'
        assert Msg(datetime.timedelta(seconds=1)).struct_dump_json() == b'{"t":"PT1S"}'
        assert (
            Msg(datetime.timedelta(seconds=-5)).struct_dump_json()
            == b'{"t":"-PT5S"}'
        )

    @pytest.mark.parametrize(
        "text",
        [
            "P110000000000000D",
            "-P110000000000000D",
            "P106751991167301D",
            "P140737488355328D",
        ],
    )
    def test_decode_out_of_range_days(self, text):
        Msg = self._msg()
        with pytest.raises(structtype.ValidationError, match="out of range"):
            Msg.struct_validate_json(json.dumps({"t": text}).encode())

    @pytest.mark.parametrize(
        "text,expected",
        [
            ("PT0S", datetime.timedelta(0)),
            ("P1D", datetime.timedelta(days=1)),
            ("P1DT2H3M4.5S", datetime.timedelta(hours=26, minutes=3, seconds=4.5)),
            ("+PT5S", datetime.timedelta(seconds=5)),
            ("-PT5S", datetime.timedelta(seconds=-5)),
            ("PT1.5H", datetime.timedelta(hours=1, minutes=30)),
            ("PT1M", datetime.timedelta(minutes=1)),
        ],
    )
    def test_decode(self, text, expected):
        Msg = self._msg()
        assert (
            Msg.struct_validate_json(json.dumps({"t": text}).encode()).t == expected
        )

    @pytest.mark.parametrize(
        "text", ["P1W", "P1Y", "junk", "", "P", "PT", "1S", "P1DT", "P1D1S", "P-1D"]
    )
    def test_decode_invalid(self, text):
        Msg = self._msg()
        with pytest.raises(structtype.ValidationError):
            Msg.struct_validate_json(json.dumps({"t": text}).encode())

    def test_wrong_type(self):
        Msg = self._msg()
        with pytest.raises(structtype.ValidationError):
            Msg.struct_validate({"t": 5})


class TestDataclassLifecycle:
    """Dataclass fields with ``default_factory``, ``init=False`` and
    ``__post_init__``, plus ``from_attributes`` input."""

    def test_default_factory_init_false_post_init(self):
        import dataclasses

        @dataclass
        class Inner:
            x: int
            y: list = dataclasses.field(default_factory=list)
            z: int = dataclasses.field(init=False, default=0)

            def __post_init__(self):
                object.__setattr__(self, "z", self.x * 2)

        class Msg(Struct):
            d: Inner

        msg = Msg.struct_validate({"d": {"x": 3}})
        assert msg.d.y == []
        assert msg.d.z == 6
        assert Msg.struct_validate_json(msg.struct_dump_json()) == msg

    def test_from_attributes(self):
        @dataclass
        class Inner:
            x: int

        class Msg(Struct):
            d: Inner

        src = type("Src", (), {"x": 7})()
        assert Msg.struct_validate({"d": src}, from_attributes=True).d == Inner(7)


class TestDumpStrSubclassAndEnum:
    def test_str_enum_value_and_dict_key(self):
        class Color(str, enum.Enum):
            RED = "red"

        class Msg(Struct):
            c: Color
            d: dict[Color, int]

        msg = Msg(Color.RED, {Color.RED: 1})
        assert msg.struct_dump() == {"c": "red", "d": {"red": 1}}
        assert msg.struct_dump(str_keys=True) == {
            "c": "red",
            "d": {"red": 1},
        }
        assert msg.struct_dump_json() == b'{"c":"red","d":{"red":1}}'

    def test_plain_str_subclass_key_works(self):
        class SubStr(str):
            pass

        class Msg(Struct):
            d: dict[SubStr, int]

        msg = Msg({SubStr("k"): 1})
        dumped = msg.struct_dump(str_keys=True)
        assert dumped == {"d": {"k": 1}}
        assert type(next(iter(dumped["d"]))) is str
        plain = msg.struct_dump()
        assert plain == {"d": {"k": 1}}
        assert type(next(iter(plain["d"]))) is str

    def test_plain_str_subclass_value_still_passes_through(self):
        class SubStr(str):
            pass

        class Msg(Struct):
            v: SubStr

        dumped = Msg(SubStr("x")).struct_dump()
        assert dumped == {"v": "x"}
        assert type(dumped["v"]) is SubStr

    def test_str_enum_builtin_types_preserved(self):
        class Color(str, enum.Enum):
            RED = "red"

        class Msg(Struct):
            c: Color
            d: dict[Color, int]

        msg = Msg(Color.RED, {Color.RED: 1})
        dumped = msg.struct_dump(builtin_types=[Color])
        assert dumped["c"] is Color.RED
        assert next(iter(dumped["d"])) is Color.RED
        with_keys = msg.struct_dump(str_keys=True, builtin_types=[Color])
        assert with_keys["c"] is Color.RED
        assert with_keys["d"] == {"red": 1}
        assert type(next(iter(with_keys["d"]))) is str


def test_struct_validate_json_alias_only():
    class Ex(Struct):
        x: Annotated[int, structtype.Field(alias="xx")]

    assert Ex.struct_validate_json(b'{"xx":1}') == Ex(1)
    with pytest.raises(
        structtype.ValidationError, match="missing required field `xx`"
    ):
        Ex.struct_validate_json(b'{"x":1}')
    # This path currently raises a message-less ValidationError, so only the
    # rejection itself can be pinned here.
    with pytest.raises(structtype.ValidationError):
        Ex.struct_validate({"x": 1}, from_attributes=True)


@pytest.mark.parametrize("n", range(508, 517))
def test_dump_json_escape_at_512_byte_boundary(n):
    class Ex(Struct):
        s: str

    value = ("x" * n) + "\n" + "tail"
    expected = b'{"s":"' + b"x" * n + b"\\n" + b'tail"}'
    buf = Ex(value).struct_dump_json()
    assert buf == expected
    assert Ex.struct_validate_json(buf) == Ex(value)


def test_validate_json_large_string_with_early_escape():
    class Ex(Struct):
        s: str

    value = "\n" + "x" * 40_000
    payload = b'{"s":"\\n' + b"x" * 40_000 + b'"}'
    assert Ex.struct_validate_json(payload).s == value

    class Nested(Struct):
        xs: list[str]

    nested_payload = b'{"xs":["\\n' + b"x" * 40_000 + b'"]}'
    assert Nested.struct_validate_json(nested_payload) == Nested([value])


@pytest.mark.parametrize("typ", [None, bool, int, float, str, list, dict, tuple])
def test_decoder_rejects_serializer_on_none_and_native_types(typ):
    with pytest.raises(TypeError, match="can not be"):
        JSONDecoder(Annotated[typ, Validator(lambda v: v)])


@pytest.mark.parametrize(
    "constraint",
    [
        structtype.BytesConstraint(min_length=1),
        structtype.CollectionConstraint(min_length=1),
    ],
)
def test_decoder_rejects_misapplied_constraints(constraint):
    with pytest.raises(TypeError, match="min_length"):
        JSONDecoder(Annotated[int, constraint])


def test_struct_dump_json_sort_keys_nested():
    class Ex(Struct):
        d: Annotated[dict[str, int], structtype.Field(alias="dd")]
        a: int

    assert Ex({"z": 1, "a": 2}, 3).struct_dump_json(sort_keys=True) == (
        b'{"dd":{"a":2,"z":1},"a":3}'
    )


def test_duplicate_json_keys_last_wins():
    class Ex(Struct):
        x: int

    assert Ex.struct_validate_json(b'{"x":1,"x":2}') == Ex(2)


def test_duplicate_tag_keys_repeated_valid_and_invalid_rejected():
    class Tagged(Struct):
        struct_config = StructConfig(tag="type")
        x: int

    # Two distinct tag values do not reveal an ordering rule: either order is
    # rejected when one value is invalid. Pin only the observable contract.
    assert Tagged.struct_validate_json(
        b'{"type":"type","type":"type","x":1}'
    ) == Tagged(1)
    with pytest.raises(structtype.ValidationError, match="Invalid value 'Other'"):
        Tagged.struct_validate_json(b'{"type":"type","type":"Other","x":1}')


class TestRoundingAndEncodingContract:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("P0.9999999999999D", datetime.timedelta(days=1)),
            ("P0.000000001005D", datetime.timedelta(microseconds=87)),
            ("PT0.000000000139H", datetime.timedelta(microseconds=1)),
            ("-P0.000000001005D", datetime.timedelta(microseconds=-87)),
            ("P1.9999999999999D", datetime.timedelta(days=2)),
        ],
    )
    def test_timedelta_fraction_rounds(self, text, expected):
        assert (
            _json_decode(json.dumps(text).encode(), type=datetime.timedelta)
            == expected
        )

    def test_negative_float_timestamp_matches_python(self):
        ts = -0.8983375002074471
        assert _json_decode(
            str(ts).encode(), type=datetime.datetime, strict=False
        ) == datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)

    @pytest.mark.parametrize("text", ["23:59:59.9999995", "23:59:59.9999999"])
    def test_time_rounding_clamps_at_end_of_day(self, text):
        assert _json_decode(
            json.dumps(text).encode(), type=datetime.time
        ) == datetime.time(23, 59, 59, 999999)

    def test_4300_digit_negative_int_accepted(self):
        digits = "1" * 4300
        assert _json_decode(("-" + digits).encode(), type=int) == int("-" + digits)

    def test_4301_digit_negative_int_rejected(self):
        with pytest.raises(structtype.ValidationError, match="out of range"):
            _json_decode(("-" + "1" * 4301).encode(), type=int)

    def test_uuid_subclass_out_of_range_int_rejected(self):
        class BigUUID(uuid.UUID):
            @property
            def int(self):
                return 2**200

        class NegUUID(uuid.UUID):
            @property
            def int(self):
                return -1

        class Msg(Struct):
            v: uuid.UUID

        with pytest.raises(structtype.SerializationError, match="uuid.int"):
            Msg(BigUUID.__new__(BigUUID)).struct_dump_json()
        with pytest.raises(structtype.SerializationError, match="uuid.int"):
            Msg(NegUUID.__new__(NegUUID)).struct_dump_json()

    def test_timezone_offset_out_of_range_rejected(self):
        class OneDayTZ(datetime.tzinfo):
            def utcoffset(self, dt):
                return datetime.timedelta(days=1)

            def dst(self, dt):
                return None

        class Msg(Struct):
            v: datetime.datetime

        dt = datetime.datetime(2020, 1, 1, tzinfo=OneDayTZ())
        with pytest.raises(structtype.SerializationError, match="timezone offset"):
            Msg(dt).struct_dump_json()
