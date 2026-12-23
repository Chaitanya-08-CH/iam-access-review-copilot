from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Text
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012  # SQLAlchemy reads this as a plain attribute
        int: BigInteger,
        str: Text,
        datetime: DateTime(timezone=True),
    }
