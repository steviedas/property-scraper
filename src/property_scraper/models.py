from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class OutwardCode(Base):
    __tablename__ = "outward_codes"
    __table_args__ = {"schema": "properties"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)


class Postcode(Base):
    __tablename__ = "postcodes"
    __table_args__ = (
        Index("ix_postcodes_outward_code_id", "outward_code_id"),
        {"schema": "properties"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    postcode: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    outward_code_id: Mapped[int] = mapped_column(
        ForeignKey("properties.outward_codes.id", ondelete="RESTRICT"),
        nullable=False,
    )


class PostcodeGroup(Base):
    __tablename__ = "postcode_groups"
    __table_args__ = {"schema": "properties"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    source_file: Mapped[str | None] = mapped_column(String(255), nullable=True)


class PostcodeGroupMember(Base):
    __tablename__ = "postcode_group_members"
    __table_args__ = (
        Index("ix_postcode_group_members_postcode_id", "postcode_id"),
        {"schema": "properties"},
    )

    group_id: Mapped[int] = mapped_column(
        ForeignKey("properties.postcode_groups.id", ondelete="CASCADE"),
        primary_key=True,
    )
    postcode_id: Mapped[int] = mapped_column(
        ForeignKey("properties.postcodes.id", ondelete="CASCADE"),
        primary_key=True,
    )


class Property(Base):
    __tablename__ = "properties"
    __table_args__ = (
        Index("ix_properties_outward_code_id", "outward_code_id"),
        Index("ix_properties_postcode_group_id", "postcode_group_id"),
        {"schema": "properties"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    listing_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    listing_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_search_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_website: Mapped[str] = mapped_column(String(64), nullable=False)
    outward_code_id: Mapped[int] = mapped_column(
        ForeignKey("properties.outward_codes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    postcode_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("properties.postcode_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
