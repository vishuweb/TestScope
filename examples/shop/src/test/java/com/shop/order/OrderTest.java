package com.shop.order;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.shop.support.OrderFixture;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;

class OrderTest extends OrderFixture {
    @Test
    void addsUpLines() {
        assertEquals(2200, order.subtotal());
        assertFalse(order.isEmpty());
    }

    @Nested
    class WhenEmpty {
        @Test
        void hasNoValue() {
            assertEquals(0, new Order().subtotal());
            assertTrue(new Order().isEmpty());
        }

        @Test
        void rejectsZeroQuantity() {
            assertThrows(IllegalArgumentException.class, () -> new OrderLine("x-1", 0, 5));
        }
    }
}
