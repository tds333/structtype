from typing import Protocol, runtime_checkable

from structtype import Struct, StructAdapter


class HasX(Protocol):
    x: int


@runtime_checkable
class HasXRuntime(Protocol):
    x: int


class Point(Struct):
    x: int


class Holder(Struct):
    value: HasXRuntime


def needs_x(value: HasX) -> int:
    return value.x


point = Point(1)
needs_x(point)

holder = Holder(value=point)
protocol_value: HasXRuntime = holder.value

adapter = StructAdapter(HasXRuntime)
adapter_value: HasXRuntime = adapter.struct_validate(point)
