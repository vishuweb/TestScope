package com.shop.pricing;

public class Discount {
    private final int percent;

    public Discount(int percent) {
        if (percent < 0 || percent > PriceRules.MAX_DISCOUNT_PERCENT) {
            throw new IllegalArgumentException("Invalid discount: " + percent);
        }
        this.percent = percent;
    }

    public int apply(int cents) {
        return cents - cents * percent / 100;
    }
}
