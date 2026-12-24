package com.shop.support;

import com.shop.order.Order;
import com.shop.order.OrderLine;
import org.junit.jupiter.api.BeforeEach;

/** Shared setup inherited by several test classes. */
public abstract class OrderFixture {
    protected Order order;

    @BeforeEach
    void createOrder() {
        order = new Order().add(new OrderLine("book-1", 2, 1000)).add(new OrderLine("pen-2", 1, 200));
    }
}
