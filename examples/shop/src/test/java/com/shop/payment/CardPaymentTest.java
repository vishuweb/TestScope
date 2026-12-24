package com.shop.payment;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class CardPaymentTest {
    @Test
    void addsAPercentageFee() {
        assertEquals(1050, new CardPayment().charge(1000));
    }
}
