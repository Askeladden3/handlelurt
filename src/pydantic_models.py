from pydantic import BaseModel, Field
from typing import List, Optional, Union, Literal
from enum import Enum

class frontpage_model(BaseModel):
    URL: str
    store: str

class chosen_urls(BaseModel):
    results: list[frontpage_model]

class Category(str, Enum):
    MEAT = "meat"
    BREAD_TOPPINGS = "bread_toppings"
    DAIRY = "dairy"
    EGGS = "eggs"
    BAKERY = "bakery"
    SEAFOOD = "seafood"
    SNACKS_CANDY = "snacks_candy"
    PIZZA = "pizza"
    SODA = "soda"
    PRODUCE = "produce"
    PANTRY = "pantry"  # tørrvarer: pasta, rice, noodles, sauces, spices, canned goods, taco kits
    OTHER = "other"

class Unit(str, Enum):
    STK = "stk"
    ML = "ml"
    L = "L"
    G = "g"
    KG = "kg"

# Optional[...] without a default = required key that may be null.
# The model must then write every key (in order) and say null explicitly,
# instead of being allowed to skip fields.
class base_deal(BaseModel):
    image_index : int = Field(description="Index of image item is from. Always provided in prompt.")
    name: str = Field(description="Product name. Do not include amount or numbers here.")
    total_mass: Optional[float] = Field(description='Total weight/volume that total_price buys. Number of pieces if unit is "stk".')
    unit: Optional[Unit] = Field(description='"stk", "kg", "g", "ml" or "L"')
    store: str = Field(description="Store that sells the items in image. Always provided in prompt.")
    brand : Optional[str] = Field(description= "If there is an identifiable brand connected to this item write it here. Otherwise, leave null.")
    category: Category = Field(description="Categorize the item based on its visual appearance and name.")
    protein_type: Optional[Literal["beef", "pork", "poultry", "lamb", "mixed", "plant_based"]] = Field(
    description="If the item is meat or bread_toppings containing meat, identify the primary protein. Otherwise, leave null.")


class standard_deal(base_deal):
    deal_type : Literal["standard_deal"] = Field(description = "Fixed label, do not look for this in text.")
    price_per_unit: float = Field(description='Price per kg or liter; per egg for eggs; per piece if unit is "stk".')
    total_price: float = Field(description='Total sale price (decimal)')

class percentage_deal(base_deal):
    deal_type : Literal["percentage_deal"] = Field(description = "Fixed label, do not look for this in text.")
    percentage_off : int = Field(description="Discount percentage")

class bogo_deal(base_deal):
    deal_type : Literal["bogo_deal"] = Field(description = "Fixed label, do not look for this in text.")
    items_received: int = Field(description="Total number of items the customer gets (e.g., 3 in '3 for 2').")
    items_paid_for: int = Field(description="Number of items the customer actually pays for (e.g., 2 in '3 for 2').")


class FlyerBatch(BaseModel):
    deals: List[Union[standard_deal, percentage_deal, bogo_deal]]