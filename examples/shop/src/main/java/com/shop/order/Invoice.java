package com.shop.order;

import com.shop.pricing.Discount;
import com.shop.pricing.TaxTable;

public class Invoice {
    private final Order order;
    private final Discount discount;

    public Invoice(Order order, Discount discount) {
        this.order = order;
        this.discount = discount;
    }

    public int total() {
        if (order.isEmpty()) {
            throw new IllegalStateException("Empty order");
        }
        int discounted = discount.apply(order.subtotal());
        return TaxTable.addTax(discounted, "standard") + new Shipping().fee(discounted);
    }
}
