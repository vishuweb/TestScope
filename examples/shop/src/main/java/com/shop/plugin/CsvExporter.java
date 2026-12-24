package com.shop.plugin;

/** Only ever created by reflection. */
public class CsvExporter implements Exporter {
    @Override
    public String export(int cents) {
        return "total," + cents;
    }
}
