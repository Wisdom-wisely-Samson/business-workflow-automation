
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.sale import Sale

from .audit_service import record_audit
from .inventory_service import get_product, reduce_stock


def confirm_payment_workflow(
    db: Session,
    order_id: int,
    amount_paid: float
):
    """
    Confirms payment and processes the order safely.
    """

    # 1. Find the order.
    order = db.query(Order).filter(
        Order.id == order_id
    ).first()

    if not order:
        return {
            "success": False,
            "message": "Order not found."
        }

    # 2. Validate the order status.
    if order.status not in [
        "PENDING_PAYMENT",
        "WAITING_FOR_STOCK"
    ]:
        return {
            "success": False,
            "message": (
                "Order cannot receive payment confirmation. "
                f"Current status: {order.status}"
            )
        }

    # 3. Validate the payment amount.
    if amount_paid <= 0:
        return {
            "success": False,
            "message": "Payment amount must be greater than zero."
        }

    if amount_paid < order.total_amount:
        return {
            "success": False,
            "message": "Payment amount is insufficient.",
            "required": order.total_amount,
            "received": amount_paid,
            "balance": order.total_amount - amount_paid
        }

    # 4. Find the product.
    product = get_product(
        db=db,
        product_id=order.product_id
    )

    if not product:
        return {
            "success": False,
            "message": "Product no longer exists."
        }

    try:

        # 5. Record the payment amount.
        order.amount_paid = amount_paid

        # 6. Check inventory.
        if product.stock < order.quantity:

            order.status = "WAITING_FOR_STOCK"

            record_audit(
                db=db,
                order_id=order.id,
                action="PAYMENT_CONFIRMED_STOCK_UNAVAILABLE",
                description=(
                    "Payment confirmed, but stock was insufficient. "
                    f"Required: {order.quantity}kg; "
                    f"available: {product.stock}kg."
                )
            )

            db.commit()

            return {
                "success": True,
                "status": "WAITING_FOR_STOCK",
                "message": (
                    "Payment confirmed. "
                    "Order is waiting for sufficient stock."
                ),
                "order_id": order.id
            }

        # 7. Prevent duplicate sales.
        existing_sale = db.query(Sale).filter(
            Sale.order_id == order.id
        ).first()

        if existing_sale:
            return {
                "success": False,
                "message": "A sale already exists for this order."
            }

        # 8. Deduct stock.
        reduce_stock(
            product=product,
            quantity=order.quantity
        )

        # 9. Record sale.
        sale = Sale(
            order_id=order.id,
            product_id=product.id,
            quantity=order.quantity,
            amount=order.total_amount,
            status="COMPLETED"
        )

        db.add(sale)

        # 10. Complete order.
        order.status = "COMPLETED"

        # 11. Record audit event.
        record_audit(
            db=db,
            order_id=order.id,
            action="PAYMENT_CONFIRMED",
            description=(
                f"Payment of {amount_paid} confirmed. "
                f"{order.quantity}kg deducted from inventory."
            )
        )

        # 12. Commit all changes.
        db.commit()

        return {
            "success": True,
            "status": "COMPLETED",
            "message": "Payment confirmed and order completed.",
            "order_id": order.id
        }

    except Exception:
        db.rollback()
        raise
