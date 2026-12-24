package com.shop.catalog;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class CategoryTest {
    @Test
    void measuresDepthRecursively() {
        Category root = new Category("all").add(new Category("books").add(new Category("fiction")));
        assertEquals(3, root.depth());
        assertEquals("all", root.name());
    }
}
