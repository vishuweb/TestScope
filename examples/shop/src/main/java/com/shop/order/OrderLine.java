package com.shop.order;

public record OrderLine(String sku, int quantity, int unitCents) {
    public OrderLine {
        if (quantity <= 0) {
            throw new IllegalArgumentException("Quantity must be positive");
        }
    }

    public int total() {
        return quantity * unitCents;
    }
}
