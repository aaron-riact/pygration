from typing import NamedTuple, List, Any

class Leaf(NamedTuple):
    name: str
    color: str = 'white'
    z_index: int = 0
    id: int = 0


class Branch(NamedTuple):
    name: str
    children: List[Any]
    id: int = 5

