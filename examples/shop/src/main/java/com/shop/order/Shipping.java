package com.shop.order;

import com.shop.pricing.PriceRules;

public class Shipping {
    private static final int FLAT_FEE = 499;

    /** Uses an inlined constant, so PriceRules is never loaded when this runs. */
    public int fee(int subtotalCents) {
        return subtotalCents >= PriceRules.FREE_SHIPPING_FROM ? 0 : FLAT_FEE;
    }
}
