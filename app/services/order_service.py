
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.sale import Sale

from .audit_service import record_audit
from .inventory_service import get_product, reduce_stock


def create_order_workflow(
    db: Session,
    customer_name: str,
    product_id: int,
    quantity: float,
    amount_paid: float
):
    """
    Creates an order and processes it according to
    inventory availability and payment status.
    """

    # 1. Validate customer name
    if not customer_name.strip():
        return {
            "success": False,
            "message": "Customer name is required."
        }

    # 2. Validate quantity
    if quantity <= 0:
        return {
            "success": False,
            "message": "Quantity must be greater than zero."
        }

    # 3. Validate payment amount
    if amount_paid < 0:
        return {
            "success": False,
            "message": "Payment amount cannot be negative."
        }

    # 4. Find product
    product = get_product(
        db=db,
        product_id=product_id
    )

    if not product:
        return {
            "success": False,
            "message": "Product not found."
        }

    # 5. Calculate order amount
    total_amount = quantity * product.price_per_kg

    try:

        # 6. Create order
        order = Order(
            customer_name=customer_name,
            product_id=product_id,
            quantity=quantity,
            total_amount=total_amount,
            amount_paid=amount_paid
        )

        db.add(order)
        db.flush()

        # 7. Check inventory
        if quantity > product.stock:

            order.status = "WAITING_FOR_STOCK"

            record_audit(
                db=db,
                order_id=order.id,
                action="WAITING_FOR_STOCK",
                description=(
                    f"Requested {quantity}kg, "
                    f"but only {product.stock}kg is available."
                )
            )

            db.commit()

            return {
                "success": False,
                "status": "WAITING_FOR_STOCK",
                "message": (
                    "Insufficient stock. "
                    "Customer and manager should be notified."
                ),
                "order_id": order.id
            }

        # 8. Check payment
        if amount_paid < total_amount:

            order.status = "PENDING_PAYMENT"

            record_audit(
                db=db,
                order_id=order.id,
                action="PENDING_PAYMENT",
                description=(
                    f"Payment pending. Required: {total_amount}; "
                    f"received: {amount_paid}."
                )
            )

            db.commit()

            return {
                "success": False,
                "status": "PENDING_PAYMENT",
                "message": (
                    "Payment is required before processing the order."
                ),
                "amount_required": total_amount,
                "amount_paid": amount_paid,
                "balance": total_amount - amount_paid,
                "order_id": order.id
            }

        # 9. Deduct stock
        reduce_stock(
            product=product,
            quantity=quantity
        )

        # 10. Record sale
        sale = Sale(
            order_id=order.id,
            product_id=product.id,
            quantity=quantity,
            amount=total_amount,
            status="COMPLETED"
        )

        db.add(sale)

        # 11. Complete order
        order.status = "COMPLETED"

        record_audit(
            db=db,
            order_id=order.id,
            action="ORDER_COMPLETED",
            description=(
                f"Order completed. "
                f"{quantity}kg deducted from inventory."
            )
        )

        # 12. Commit all successful changes
        db.commit()

        return {
            "success": True,
            "status": "COMPLETED",
            "message": "Order processed successfully.",
            "order_id": order.id
        }

    except Exception:

        # Undo all changes in this transaction
        db.rollback()

        raise
