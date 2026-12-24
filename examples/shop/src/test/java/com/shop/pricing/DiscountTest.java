package com.shop.pricing;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

class DiscountTest {
    @Test
    void reducesThePrice() {
        assertEquals(900, new Discount(10).apply(1000));
    }

    @Test
    void acceptsTheMaximum() {
        assertEquals(500, new Discount(50).apply(1000));
        assertThrows(IllegalArgumentException.class, () -> new Discount(51));
    }
}
