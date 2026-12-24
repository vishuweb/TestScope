package com.shop.catalog;

public final class SkuParser {
    private SkuParser() {
    }

    /** Throws at once for null: line coverage tools can report this method as never run. */
    public static int parse(String sku) {
        return Integer.parseInt(sku.substring(sku.indexOf('-') + 1));
    }
}
