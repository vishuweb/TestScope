package com.shop.catalog;

import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

class SkuParserTest {
    @Test
    void failsFastOnNull() {
        assertThrows(NullPointerException.class, () -> SkuParser.parse(null));
    }
}
