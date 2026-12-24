package com.shop.catalog;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;

class ProductFileTest {
    @Test
    void listsTwoProducts() throws Exception {
        try (var in = ProductFileTest.class.getResourceAsStream("/products.csv")) {
            assertEquals(2, new String(in.readAllBytes(), StandardCharsets.UTF_8).lines().count());
        }
    }
}
