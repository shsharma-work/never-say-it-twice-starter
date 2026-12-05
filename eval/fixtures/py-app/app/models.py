from dataclasses import dataclass, field
from typing import List


@dataclass
class LineItem:
    sku: str
    quantity: int
    unit_price: int


@dataclass
class Order:
    id: int
    customer: str
    items: List[LineItem] = field(default_factory=list)
