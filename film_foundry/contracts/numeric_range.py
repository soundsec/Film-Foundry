"""Numeric bounds reported by material validators."""


class NumericRangeError(ValueError):
    def __init__(self, message, low, high):
        super().__init__(message)
        self.low = low
        self.high = high
