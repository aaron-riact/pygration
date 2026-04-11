from typing import NamedTuple, List, Any

class Leaf(NamedTuple):
    name: str
    color: str = 'white'


class Branch(NamedTuple):
    name: str
    children: List[Any]

