package com.shop.payment;

public class CardPayment extends BasePayment {
    @Override
    public int feeFor(int cents) {
        return super.feeFor(cents) + cents * 2 / 100;
    }
}
