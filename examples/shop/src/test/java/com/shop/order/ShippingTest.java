package com.shop.order;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class ShippingTest {
    @Test
    void isFreeFromTheLimit() {
        assertEquals(499, new Shipping().fee(4999));
        assertEquals(0, new Shipping().fee(5000));
    }
}
