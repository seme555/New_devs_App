import logging
from decimal import Decimal
from typing import Dict, Any, Optional

from sqlalchemy import text

from app.core.database_pool import db_pool

logger = logging.getLogger(__name__)


async def _get_session():
    # Reuse the process-wide pool instead of creating a new engine per request.
    await db_pool.initialize()
    if not db_pool.session_factory:
        raise RuntimeError("Database pool not available")
    return db_pool.get_session()


async def calculate_monthly_revenue(
    property_id: str, tenant_id: str, month: int, year: int
) -> Dict[str, Any]:
    """
    Calculates revenue for a specific month.

    Month boundaries are evaluated in the property's own timezone (not UTC),
    so a booking at 2024-02-29 23:30 UTC in Paris counts towards March.
    """
    query = text("""
        SELECT
            COALESCE(SUM(r.total_amount), 0) AS total_revenue,
            COUNT(r.id) AS reservation_count
        FROM properties p
        LEFT JOIN reservations r
            ON r.property_id = p.id
            AND r.tenant_id = p.tenant_id
            AND r.check_in_date >= (make_date(:year, :month, 1)::timestamp AT TIME ZONE p.timezone)
            AND r.check_in_date < ((make_date(:year, :month, 1) + INTERVAL '1 month')::timestamp AT TIME ZONE p.timezone)
        WHERE p.id = :property_id AND p.tenant_id = :tenant_id
        GROUP BY p.id
    """)

    async with await _get_session() as session:
        result = await session.execute(query, {
            "property_id": property_id,
            "tenant_id": tenant_id,
            "month": month,
            "year": year,
        })
        row = result.fetchone()

    return _build_summary(property_id, tenant_id, row)


async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database.
    """
    query = text("""
        SELECT
            property_id,
            SUM(total_amount) as total_revenue,
            COUNT(*) as reservation_count
        FROM reservations
        WHERE property_id = :property_id AND tenant_id = :tenant_id
        GROUP BY property_id
    """)

    async with await _get_session() as session:
        result = await session.execute(query, {
            "property_id": property_id,
            "tenant_id": tenant_id
        })
        row = result.fetchone()

    return _build_summary(property_id, tenant_id, row)


def _build_summary(property_id: str, tenant_id: str, row: Optional[Any]) -> Dict[str, Any]:
    # Keep money as Decimal (serialised as string) end to end - never float.
    total_revenue = Decimal(str(row.total_revenue)) if row and row.total_revenue is not None else Decimal("0")
    return {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "total": str(total_revenue),
        "currency": "USD",
        "count": row.reservation_count if row else 0,
    }
