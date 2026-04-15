"""Currency and unit conversion transformations.

Provides:
- Currency conversion with configurable exchange rates
- Metric <-> Imperial conversions
- Temperature scale conversions
"""

from __future__ import annotations

import time
from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Currency conversion
# ---------------------------------------------------------------------------

class ExchangeRateCache:
    """In-memory exchange rate cache with TTL."""

    _instance: ExchangeRateCache | None = None

    def __init__(self) -> None:
        # Base rates relative to USD (1 USD = X units)
        self._rates: dict[str, float] = {
            "USD": 1.0,
            "EUR": 0.92,
            "GBP": 0.79,
            "JPY": 149.50,
            "CNY": 7.24,
            "INR": 83.12,
            "IDR": 15650.0,
            "SGD": 1.34,
            "MYR": 4.72,
            "THB": 35.80,
            "AUD": 1.53,
            "CAD": 1.36,
            "CHF": 0.88,
            "KRW": 1320.0,
            "BRL": 4.97,
            "MXN": 17.15,
            "PHP": 56.10,
            "VND": 24350.0,
        }
        self._last_updated = time.monotonic()
        self._ttl_seconds = 3600  # 1 hour default

    @classmethod
    def get(cls) -> ExchangeRateCache:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def set_rates(self, rates: dict[str, float], base: str = "USD") -> None:
        """Update exchange rates. Rates should be relative to the base currency."""
        if base != "USD":
            usd_rate = rates.get("USD")
            if usd_rate is None:
                raise TransformationError(
                    f"Cannot normalize rates: USD rate missing from base '{base}'"
                )
            # Normalize to USD base
            self._rates = {k: v / usd_rate for k, v in rates.items()}
            self._rates["USD"] = 1.0
        else:
            self._rates = dict(rates)
            self._rates["USD"] = 1.0
        self._last_updated = time.monotonic()
        logger.info("exchange_rates_updated", count=len(self._rates))

    def get_rate(self, from_currency: str, to_currency: str) -> float:
        """Get exchange rate from one currency to another."""
        from_c = from_currency.upper().strip()
        to_c = to_currency.upper().strip()

        if from_c == to_c:
            return 1.0

        from_rate = self._rates.get(from_c)
        to_rate = self._rates.get(to_c)

        if from_rate is None:
            raise TransformationError(
                f"Unknown currency: '{from_c}'",
                detail={"available": sorted(self._rates.keys())},
            )
        if to_rate is None:
            raise TransformationError(
                f"Unknown currency: '{to_c}'",
                detail={"available": sorted(self._rates.keys())},
            )

        return to_rate / from_rate

    @property
    def supported_currencies(self) -> list[str]:
        return sorted(self._rates.keys())

    @property
    def is_stale(self) -> bool:
        return (time.monotonic() - self._last_updated) > self._ttl_seconds


def convert_currency(
    value: Any,
    *,
    from_currency: str,
    to_currency: str,
    decimals: int = 2,
    **_: Any,
) -> float:
    """Convert a monetary value between currencies."""
    amount = float(value)
    cache = ExchangeRateCache.get()
    rate = cache.get_rate(from_currency, to_currency)
    return round(amount * rate, decimals)


# ---------------------------------------------------------------------------
# Length conversions
# ---------------------------------------------------------------------------

_LENGTH_TO_METERS: dict[str, float] = {
    "m": 1.0,
    "km": 1000.0,
    "cm": 0.01,
    "mm": 0.001,
    "mi": 1609.344,
    "yd": 0.9144,
    "ft": 0.3048,
    "in": 0.0254,
    "nm": 1852.0,  # nautical mile
}


def convert_length(
    value: Any,
    *,
    from_unit: str,
    to_unit: str,
    decimals: int = 4,
    **_: Any,
) -> float:
    """Convert between length units."""
    from_factor = _LENGTH_TO_METERS.get(from_unit.lower())
    to_factor = _LENGTH_TO_METERS.get(to_unit.lower())
    if from_factor is None:
        raise TransformationError(
            f"Unknown length unit: '{from_unit}'",
            detail={"available": sorted(_LENGTH_TO_METERS.keys())},
        )
    if to_factor is None:
        raise TransformationError(
            f"Unknown length unit: '{to_unit}'",
            detail={"available": sorted(_LENGTH_TO_METERS.keys())},
        )
    meters = float(value) * from_factor
    return round(meters / to_factor, decimals)


# ---------------------------------------------------------------------------
# Weight conversions
# ---------------------------------------------------------------------------

_WEIGHT_TO_KG: dict[str, float] = {
    "kg": 1.0,
    "g": 0.001,
    "mg": 0.000001,
    "lb": 0.453592,
    "oz": 0.0283495,
    "st": 6.35029,  # stone
    "t": 1000.0,     # metric ton
    "ton": 907.185,   # US short ton
}


def convert_weight(
    value: Any,
    *,
    from_unit: str,
    to_unit: str,
    decimals: int = 4,
    **_: Any,
) -> float:
    """Convert between weight units."""
    from_factor = _WEIGHT_TO_KG.get(from_unit.lower())
    to_factor = _WEIGHT_TO_KG.get(to_unit.lower())
    if from_factor is None:
        raise TransformationError(
            f"Unknown weight unit: '{from_unit}'",
            detail={"available": sorted(_WEIGHT_TO_KG.keys())},
        )
    if to_factor is None:
        raise TransformationError(
            f"Unknown weight unit: '{to_unit}'",
            detail={"available": sorted(_WEIGHT_TO_KG.keys())},
        )
    kg = float(value) * from_factor
    return round(kg / to_factor, decimals)


# ---------------------------------------------------------------------------
# Volume conversions
# ---------------------------------------------------------------------------

_VOLUME_TO_LITERS: dict[str, float] = {
    "l": 1.0,
    "ml": 0.001,
    "gal": 3.78541,     # US gallon
    "qt": 0.946353,     # US quart
    "pt": 0.473176,     # US pint
    "cup": 0.236588,    # US cup
    "fl_oz": 0.0295735, # US fluid ounce
    "tbsp": 0.0147868,
    "tsp": 0.00492892,
    "m3": 1000.0,
    "gal_uk": 4.54609,  # Imperial gallon
}


def convert_volume(
    value: Any,
    *,
    from_unit: str,
    to_unit: str,
    decimals: int = 4,
    **_: Any,
) -> float:
    """Convert between volume units."""
    from_factor = _VOLUME_TO_LITERS.get(from_unit.lower())
    to_factor = _VOLUME_TO_LITERS.get(to_unit.lower())
    if from_factor is None:
        raise TransformationError(
            f"Unknown volume unit: '{from_unit}'",
            detail={"available": sorted(_VOLUME_TO_LITERS.keys())},
        )
    if to_factor is None:
        raise TransformationError(
            f"Unknown volume unit: '{to_unit}'",
            detail={"available": sorted(_VOLUME_TO_LITERS.keys())},
        )
    liters = float(value) * from_factor
    return round(liters / to_factor, decimals)


# ---------------------------------------------------------------------------
# Temperature conversions
# ---------------------------------------------------------------------------

def convert_temperature(
    value: Any,
    *,
    from_scale: str,
    to_scale: str,
    decimals: int = 2,
    **_: Any,
) -> float:
    """Convert between temperature scales: celsius, fahrenheit, kelvin."""
    v = float(value)
    f = from_scale.lower().strip()
    t = to_scale.lower().strip()

    # Normalize aliases
    aliases = {"c": "celsius", "f": "fahrenheit", "k": "kelvin"}
    f = aliases.get(f, f)
    t = aliases.get(t, t)

    if f == t:
        return round(v, decimals)

    # Convert to Celsius first
    if f == "celsius":
        c = v
    elif f == "fahrenheit":
        c = (v - 32) * 5 / 9
    elif f == "kelvin":
        c = v - 273.15
    else:
        raise TransformationError(
            f"Unknown temperature scale: '{from_scale}'",
            detail={"available": ["celsius", "fahrenheit", "kelvin"]},
        )

    # Convert from Celsius to target
    if t == "celsius":
        result = c
    elif t == "fahrenheit":
        result = c * 9 / 5 + 32
    elif t == "kelvin":
        result = c + 273.15
    else:
        raise TransformationError(
            f"Unknown temperature scale: '{to_scale}'",
            detail={"available": ["celsius", "fahrenheit", "kelvin"]},
        )

    return round(result, decimals)


# ---------------------------------------------------------------------------
# Unified conversion dispatcher
# ---------------------------------------------------------------------------

_CONVERTERS = {
    "currency": convert_currency,
    "length": convert_length,
    "weight": convert_weight,
    "volume": convert_volume,
    "temperature": convert_temperature,
}


def convert_unit(
    value: Any,
    *,
    conversion_type: str,
    **kwargs: Any,
) -> float:
    """Unified entry point for any unit conversion."""
    fn = _CONVERTERS.get(conversion_type.lower())
    if fn is None:
        raise TransformationError(
            f"Unknown conversion type: '{conversion_type}'",
            detail={"available": sorted(_CONVERTERS.keys())},
        )
    return fn(value, **kwargs)
