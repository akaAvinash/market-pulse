from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext


@dataclass(frozen=True)
class PremiumResult:
    exit: Decimal
    quantity: int
    premium_paid: Decimal | None
    per_lot: Decimal
    gross: Decimal
    net: Decimal


def calculate(entry: str, movement: str, lot_size: int, lots: int,
              fees: str, *, points: bool, short: bool) -> PremiumResult:
    if type(lots) is not int or type(lot_size) is not int or min(lots, lot_size) < 1:
        raise ValueError("Lot size and lots must be positive integers.")
    try:
        price, value, charges = map(Decimal, (entry, movement, fees))
        if not all(number.is_finite() for number in (price, value, charges)):
            raise ValueError("Enter finite numeric values.")
        if any(number and abs(number.adjusted()) > 18 for number in (price, value, charges)):
            raise ValueError("Enter values between 10⁻¹⁸ and 10¹⁹ in magnitude, or zero.")
        with localcontext() as context:
            context.prec = 50
            exit_price = price + value if points else value
            if min(price, exit_price, charges) < 0:
                raise ValueError("Entry, exit and charges must be zero or greater.")
            quantity = lot_size * lots
            delta = price - exit_price if short else exit_price - price
            gross = delta * quantity
            return PremiumResult(exit_price, quantity, None if short else price * quantity,
                                 delta * lot_size, gross, gross - charges)
    except DecimalException as exc:
        raise ValueError("Enter valid numeric values.") from exc
