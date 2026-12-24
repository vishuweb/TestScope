package com.shop.payment;

public abstract class BasePayment implements PaymentMethod {
    @Override
    public int feeFor(int cents) {
        return 30;
    }

    public String label() {
        return "payment";
    }
}
