package com.shop.plugin;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class ExporterLoaderTest {
    @Test
    void loadsByName() {
        assertEquals("total,5", ExporterLoader.load("Csv").export(5));
    }

    @Test
    void fallsBackWhenTheClassIsMissing() {
        assertEquals("unsupported", ExporterLoader.load("Json").export(5));
    }
}
