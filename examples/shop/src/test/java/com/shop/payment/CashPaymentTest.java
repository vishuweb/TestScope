package com.shop.payment;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class CashPaymentTest {
    @Test
    void usesTheInheritedFee() {
        PaymentMethod cash = new CashPayment();
        assertEquals(1030, cash.charge(1000));
        assertEquals("payment", new CashPayment().label());
    }
}
