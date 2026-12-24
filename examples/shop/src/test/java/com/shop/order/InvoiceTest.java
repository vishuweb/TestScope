package com.shop.order;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.shop.pricing.Discount;
import com.shop.support.OrderFixture;
import org.junit.jupiter.api.Test;

class InvoiceTest extends OrderFixture {
    @Test
    void combinesDiscountTaxAndShipping() {
        // 2200 less 10% is 1980, plus 20% tax is 2376, plus 499 shipping.
        assertEquals(2875, new Invoice(order, new Discount(10)).total());
    }

    @Test
    void rejectsEmptyOrders() {
        assertThrows(IllegalStateException.class, () -> new Invoice(new Order(), new Discount(0)).total());
    }
}
