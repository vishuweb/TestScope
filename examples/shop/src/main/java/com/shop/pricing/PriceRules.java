package com.shop.pricing;

/** Compile-time constants. javac copies these values into every class that uses them. */
public final class PriceRules {
    public static final int FREE_SHIPPING_FROM = 5000;
    public static final int MAX_DISCOUNT_PERCENT = 50;

    private PriceRules() {
    }
}
