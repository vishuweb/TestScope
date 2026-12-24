package com.shop.order;

import java.util.ArrayList;
import java.util.List;

public class Order {
    private final List<OrderLine> lines = new ArrayList<>();

    public Order add(OrderLine line) {
        lines.add(line);
        return this;
    }

    public int subtotal() {
        return lines.stream().mapToInt(OrderLine::total).sum();
    }

    public boolean isEmpty() {
        return lines.isEmpty();
    }
}
