package com.shop.pricing;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class TaxTableTest {
    @ParameterizedTest
    @CsvSource({"standard,1200", "reduced,1050"})
    void addsTax(String kind, int expected) {
        assertEquals(expected, TaxTable.addTax(1000, kind));
    }

    @Test
    void rejectsUnknownKinds() {
        assertThrows(IllegalArgumentException.class, () -> TaxTable.addTax(1000, "none"));
    }
}
