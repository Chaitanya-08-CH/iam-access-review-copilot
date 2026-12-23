# The largest ID the database can hold. Anything above it can't exist.
MAX_ID = 2**63 - 1


def parse_id(value: str) -> int | None:
    """Read an ID from a form or address. None if it can't be one."""
    is_valid = value.isascii() and value.isdecimal() and len(value) <= len(str(MAX_ID))
    return int(value) if is_valid and int(value) <= MAX_ID else None
