package com.shop.tool;

/** Deliberately has no test, to show the "no test loads this class" warning. */
public class LegacyExport {
    public String export(int cents) {
        return "legacy;" + cents;
    }
}
