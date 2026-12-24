from datetime import date as Date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from babel.numbers import get_currency_precision
from .currency import VALID

Category = Literal['Food & Dining', 'Groceries', 'Shopping', 'Transportation', 'Healthcare', 'Education', 'Entertainment', 'Others']
CATEGORIES = list(Category.__args__)

class ExpenseDraft(BaseModel):
    vendor_name: str | None = None
    date: Date | None = None
    total_amount: Decimal | None = Field(default=None, ge=0, le=10**12, decimal_places=4, allow_inf_nan=False)
    currency: str | None = None
    expense_category: Category = 'Others'

    @field_validator('currency', mode='before')
    @classmethod
    def currency_code(cls, value):
        if value is None:
            return None
        if not isinstance(value,str) or value.strip().upper() not in VALID:
            raise ValueError('Enter a valid ISO currency code (e.g. USD, EUR, VND)')
        return value.strip().upper()

class Expense(ExpenseDraft):
    vendor_name: str = Field(min_length=1, max_length=200)
    date: Date
    total_amount: Decimal = Field(ge=0, le=10**12, decimal_places=4, allow_inf_nan=False)
    currency: str

    @field_validator('vendor_name')
    @classmethod
    def clean_vendor(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Vendor cannot be blank')
        return value

    @model_validator(mode='after')
    def validate_minor_units(self):
        quantum = Decimal(1).scaleb(-get_currency_precision(self.currency))
        if self.total_amount != self.total_amount.quantize(quantum):
            raise ValueError('Amount has too many fractional digits for this currency')
        self.total_amount = self.total_amount.quantize(quantum)
        return self
