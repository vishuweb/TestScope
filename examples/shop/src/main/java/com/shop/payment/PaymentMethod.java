package com.shop.payment;

public interface PaymentMethod {
    int feeFor(int cents);

    default int charge(int cents) {
        return cents + feeFor(cents);
    }
}
