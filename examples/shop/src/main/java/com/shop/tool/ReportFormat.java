package com.shop.tool;

final class ReportFormat {
    private ReportFormat() {
    }

    static String line(String value) {
        return "report:" + value;
    }
}
