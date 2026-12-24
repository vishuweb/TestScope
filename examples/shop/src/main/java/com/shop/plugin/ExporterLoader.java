package com.shop.plugin;

public final class ExporterLoader {
    private ExporterLoader() {
    }

    public static Exporter load(String format) {
        String name = "com.shop.plugin." + format + "Exporter";
        try {
            return (Exporter) Class.forName(name).getDeclaredConstructor().newInstance();
        } catch (ReflectiveOperationException e) {
            return cents -> "unsupported";
        }
    }
}
