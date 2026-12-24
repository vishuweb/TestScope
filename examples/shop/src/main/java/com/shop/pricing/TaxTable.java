package com.shop.pricing;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.util.Properties;

/** Loads its data once per JVM, in a static initialiser. */
public final class TaxTable {
    private static final Properties RATES = load();

    private TaxTable() {
    }

    private static Properties load() {
        try (InputStream in = TaxTable.class.getResourceAsStream("/tax.properties")) {
            Properties p = new Properties();
            p.load(in);
            return p;
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    public static int addTax(int cents, String kind) {
        String rate = RATES.getProperty(kind);
        if (rate == null) {
            throw new IllegalArgumentException("Unknown tax kind: " + kind);
        }
        return cents + cents * Integer.parseInt(rate) / 100;
    }
}
